from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class MobilePlanInfo(BaseModel):
    id: Optional[int] = None
    photo_url: Optional[str] = None


class MobileFloorItem(BaseModel):
    id: int
    name: str
    sort_order: int
    plan: MobilePlanInfo


class MobileStructureItem(BaseModel):
    id: int
    name: str
    floors: list[MobileFloorItem]


class MobileBuildingItem(BaseModel):
    id: int
    name: str
    structures: list[MobileStructureItem]


class MobileCampusItem(BaseModel):
    id: int
    name: str
    buildings: list[MobileBuildingItem]


class MobileObjectTypeShort(BaseModel):
    id: int
    name: str


class MobileObjectOnPlan(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    object_type: MobileObjectTypeShort
    polygon_points: Optional[list[dict]] = None
    nav_node_ids: list[int] = []
    entry_node_type: Optional[str] = None


class MobileObjectSearchResult(BaseModel):
    id: int
    kind: str = "object"           # "object" — DB Object; "node" — bare NavNode (e.g. exit)
    name: str
    description: Optional[str] = None
    object_type_id: Optional[int] = None
    object_type_name: str           # for "node" entries — human-readable node type label
    node_type: Optional[str] = None  # entry node type (room/toilet/exit/...) when known
    floor_id: int
    floor_name: str
    structure_id: int
    structure_name: str
    building_id: int
    building_name: str
    campus_id: int
    campus_name: str


class MobileObjectDetail(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    object_type_id: int
    object_type_name: str
    floor_id: int
    floor_name: str
    structure_id: int
    structure_name: str
    building_id: int
    building_name: str
    campus_id: int
    campus_name: str
    plan_id: Optional[int] = None
    plan_photo_url: Optional[str] = None
    image_pixel_width: Optional[float] = None
    image_pixel_height: Optional[float] = None
    polygon_points: Optional[list[dict]] = None
    nav_node_ids: list[int] = []


class MobileFloorWithPlan(BaseModel):
    id: int
    name: str
    sort_order: int
    plan_id: Optional[int] = None
    plan_photo_url: Optional[str] = None


class MobileFloorPlanResponse(BaseModel):
    floor_id: int
    floor_name: str
    plan_id: Optional[int] = None
    plan_photo_url: Optional[str] = None
    # Original image dimensions in pixels (real_width * resolution, real_height * resolution).
    # Use these to compute the scale factor: scale = rendered_size / image_pixel_width (or height).
    # polygon_points and nav_node coordinates are in this pixel coordinate space.
    image_pixel_width: Optional[float] = None
    image_pixel_height: Optional[float] = None
    objects: list[MobileObjectOnPlan]


class OfflineVersionResponse(BaseModel):
    """Cheap "did anything change?" check — see app/api/mobile.py:_compute_versions."""
    version: str
    content_revision: int = 0


class OfflinePlanOut(BaseModel):
    id: int
    floor_id: int
    photo_url: Optional[str] = None
    # Стабильный относительный путь (GET -> 307 на актуальный URL); None, если картинки нет.
    plan_image_path: Optional[str] = None
    real_width: Optional[float] = None
    real_height: Optional[float] = None
    resolution: Optional[float] = None
    image_pixel_width: Optional[float] = None
    image_pixel_height: Optional[float] = None


class OfflineFloorOut(BaseModel):
    id: int
    name: str
    sort_order: int
    # Числовой уровень этажа (Floor.level); None — клиент берёт номер из имени
    level: Optional[float] = None
    plan: Optional[OfflinePlanOut] = None


class OfflineNavNodeOut(BaseModel):
    id: int
    plan_id: int
    x: float
    y: float
    name: Optional[str] = None
    node_type: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    # Шахта (stairs/elevator); None — связь по имени. Старые клиенты поле игнорируют.
    shaft_id: Optional[int] = None
    # Класс выхода (exit): 'outside' | 'inside'; уличные переходы только внутри одного класса
    exit_zone: str = "outside"


class OfflineNavEdgeOut(BaseModel):
    id: int
    from_node_id: int
    to_node_id: int
    distance: float
    weight: float
    waypoints: Optional[list[dict]] = None


class OfflineObjectOut(BaseModel):
    id: int
    plan_id: int
    object_type_id: int
    object_type_name: str
    name: str
    description: Optional[str] = None
    polygon_points: Optional[list[dict]] = None
    entry_node_ids: list[int] = []


class OfflineCrossStructureEdgeOut(BaseModel):
    """Ребро, один конец которого в этой структуре, а другой — в другой (старые клиенты поле игнорируют)."""
    id: int
    from_node_id: int
    to_node_id: int
    distance: float
    weight: float
    waypoints: Optional[list[dict]] = None
    from_plan_id: int
    to_plan_id: int
    from_structure_id: int
    to_structure_id: int


class OfflineOutdoorLinkOut(BaseModel):
    """Пешеходный переход между двумя exit-узлами (from_node_id < to_node_id); path — от from к to."""
    from_node_id: int
    to_node_id: int
    distance_m: float
    duration_s: Optional[float] = None
    blocked: bool = False
    path: Optional[list[dict]] = None   # [{"lat", "lon"}, ...]


class OfflineExportResponse(BaseModel):
    # Версия формата экспорта (не контента). Растёт только при несовместимых изменениях.
    schema_version: int = 1
    version: str
    content_revision: int = 0
    structure_id: int
    structure_name: str
    building_id: Optional[int] = None
    building_name: str
    campus_id: Optional[int] = None
    campus_name: str
    floors: list[OfflineFloorOut]
    nav_nodes: list[OfflineNavNodeOut]
    nav_edges: list[OfflineNavEdgeOut]
    objects: list[OfflineObjectOut]
    # Рёбра через границу структуры и узлы их внешних концов (nav_edges содержит только рёбра,
    # у которых from_node в этой структуре — с возможно "висящим" to_node).
    cross_structure_edges: list[OfflineCrossStructureEdgeOut] = []
    external_nav_nodes: list[OfflineNavNodeOut] = []
    # Уличные переходы, у которых хотя бы один конец — exit-узел этой структуры (второй конец
    # может быть в другой структуре; клиент дедуплицирует пары между структурами).
    outdoor_links: list[OfflineOutdoorLinkOut] = []


class OfflineManifestImage(BaseModel):
    plan_id: int
    updated_at: Optional[datetime] = None
    size_bytes: Optional[int] = None


class OfflineManifestStructure(BaseModel):
    structure_id: int
    structure_name: str
    building_id: int
    building_name: str
    campus_id: int
    campus_name: str
    version: str
    content_revision: int
    plan_count: int
    images: list[OfflineManifestImage]


class RouteRequest(BaseModel):
    avoid_stairs: Optional[bool] = None
    exclude_stairs: bool = False
    # Exactly one of (from_object_id, from_node_id) and (to_object_id, to_node_id) must be set.
    from_object_id: Optional[int] = None
    to_object_id: Optional[int] = None
    from_node_id: Optional[int] = None
    to_node_id: Optional[int] = None


class RouteStep(BaseModel):
    step: int
    instruction: str
    # Icon hint: start | destination | straight | turn_left | turn_right |
    #            stairs_up | stairs_down | elevator_up | elevator_down | exit | door
    direction: str
    distance_m: float   # distance from this waypoint to the next step (0 for last)
    node_id: int
    node_type: str
    node_name: Optional[str] = None
    plan_id: int
    floor_name: str
    x: float
    y: float
    lat: Optional[float] = None
    lon: Optional[float] = None
    # Lets the client tell "outdoor jump between structures of the same building"
    # (handled entirely in-app) apart from "outdoor jump between different buildings"
    # (no indoor data for the gap — hands off to an external maps app).
    building_name: str = ""
    # У шага-выхода, после которого идёт уличный переход по посчитанной ссылке: путь по улице
    # [{"lat", "lon"}, ...] к следующему выходу (для карты). Иначе отсутствует/null.
    outdoor_path: Optional[list[dict]] = None


class PlanSegment(BaseModel):
    plan_id: int
    floor_id: int
    floor_name: str
    plan_photo_url: Optional[str] = None
    image_pixel_width: Optional[float] = None
    image_pixel_height: Optional[float] = None
    # Real width of the plan in metres (None if unknown): lets the client pick an initial zoom by scale.
    real_width: Optional[float] = None
    # Ordered coordinates for drawing the route polyline on the plan image
    polyline: list[dict]


class RouteResponse(BaseModel):
    from_object_id: Optional[int] = None
    to_object_id: Optional[int] = None
    from_node_id: Optional[int] = None
    to_node_id: Optional[int] = None
    total_distance: float  # metres
    steps: list[RouteStep]
    segments: list[PlanSegment]
