"""
Уличные переходы между выходами: пешеходные расстояния и пути через OpenRouteService (ORS,
профиль foot-walking), сохранение в outdoor_link.

Считается один раз (recompute_all), дальше значения лежат в БД, правятся руками и уходят в
офлайн-экспорт; маршрутизатор берёт их вместо прямой (Haversine) — см. routing.build_graph.

Ключ ORS берётся только из settings.ors_api_key (env ORS_API_KEY). Он не логируется, не попадает
в тексты исключений и ответы API: все сообщения об ошибках проходят через _scrub().
Бесплатный лимит ORS: Directions 2000/сутки и 40/мин, поэтому запросы троттлятся (по умолчанию
не чаще 30 в минуту), а 429/5xx и сетевые сбои повторяются с задержкой.
"""
import json
import logging
import math
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Floor, NavNode, OutdoorLink, Plan
from app.services.structure_revision import bump_for_nodes

log = logging.getLogger(__name__)

PROFILE = "foot-walking"
MAX_REQUESTS_PER_MINUTE = 30
DEFAULT_MIN_INTERVAL_S = 60.0 / MAX_REQUESTS_PER_MINUTE
DEFAULT_TIMEOUT_S = 20.0
DEFAULT_RETRIES = 3
DEFAULT_RETRY_BACKOFF_S = 5.0

SOURCE_ORS = "ors"
SOURCE_MANUAL = "manual"

NOT_CONFIGURED_MESSAGE = "ORS_API_KEY не задан"


class OrsError(Exception):
    """Сбой запроса к ORS; текст не содержит ключа."""


class OrsNotConfigured(OrsError):
    """Ключ ORS не задан (API отвечает 503)."""

    def __init__(self) -> None:
        super().__init__(NOT_CONFIGURED_MESSAGE)


@dataclass
class PairResult:
    distance_m: float
    duration_s: Optional[float]
    path: list[dict]   # [{"lat", "lon"}, ...] от первой точки ко второй


@dataclass
class HttpResponse:
    status: int
    body: bytes
    retry_after_s: Optional[float] = None


HttpPost = Callable[[str, dict, bytes, float], HttpResponse]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat, dlon = p2 - p1, math.radians(lon2) - math.radians(lon1)
    h = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


def _urllib_post(url: str, headers: dict, body: bytes, timeout: float) -> HttpResponse:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return HttpResponse(resp.status, resp.read())
    except urllib.error.HTTPError as e:
        retry_after = None
        raw = e.headers.get("Retry-After") if e.headers else None
        if raw:
            try:
                retry_after = float(raw)
            except ValueError:
                pass
        return HttpResponse(e.code, e.read() or b"", retry_after)
    # URLError/timeout пробрасываются: клиент ловит их сам и маскирует


class OrsClient:
    """Клиент ORS Directions: троттлинг, повторы на 429/5xx/сети, таймаут. Ключ в ошибки не попадает."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        http_post: Optional[HttpPost] = None,
        min_interval_s: float = DEFAULT_MIN_INTERVAL_S,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        retries: int = DEFAULT_RETRIES,
        retry_backoff_s: float = DEFAULT_RETRY_BACKOFF_S,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        key = settings.ors_api_key if api_key is None else api_key
        if not key:
            raise OrsNotConfigured()
        self._key = key
        self._base_url = (base_url or settings.ors_base_url).rstrip("/")
        self._http_post = http_post or _urllib_post
        self._min_interval = min_interval_s
        self._timeout = timeout_s
        self._retries = retries
        self._backoff = retry_backoff_s
        self._sleep = sleep
        self._clock = clock
        self._last_request: Optional[float] = None

    def __repr__(self) -> str:   # на случай логирования объекта
        return f"OrsClient(base_url={self._base_url!r})"

    def _scrub(self, text: str) -> str:
        return text.replace(self._key, "***")

    def _throttle(self) -> None:
        if self._last_request is not None and self._min_interval > 0:
            wait = self._min_interval - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def route(self, a: tuple[float, float], b: tuple[float, float]) -> PairResult:
        """a, b — (lat, lon). Пешеходный маршрут a → b."""
        url = f"{self._base_url}/v2/directions/{PROFILE}/geojson"
        body = json.dumps({"coordinates": [[a[1], a[0]], [b[1], b[0]]]}).encode()
        headers = {
            "Authorization": self._key,
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/geo+json, application/json",
        }
        last_error = "нет ответа"
        for attempt in range(self._retries + 1):
            self._throttle()
            retry_after: Optional[float] = None
            try:
                resp = self._http_post(url, headers, body, self._timeout)
            except Exception as e:   # сеть/таймаут: текст исключения может содержать URL, ключа в нём нет
                last_error = self._scrub(f"сетевая ошибка ({type(e).__name__})")
            else:
                if resp.status == 200:
                    return self._parse(resp.body)
                snippet = self._scrub(resp.body[:300].decode("utf-8", "replace"))
                last_error = f"HTTP {resp.status}: {snippet}"
                if resp.status != 429 and resp.status < 500:
                    raise OrsError(last_error)   # 4xx кроме 429 повтором не лечится
                retry_after = resp.retry_after_s
            if attempt < self._retries:
                self._sleep(retry_after if retry_after else self._backoff * (attempt + 1))
        raise OrsError(f"ORS недоступен после {self._retries + 1} попыток: {last_error}")

    def _parse(self, body: bytes) -> PairResult:
        try:
            data = json.loads(body)
            feature = data["features"][0]
            summary = feature["properties"]["summary"]
            coords = feature["geometry"]["coordinates"]
            return PairResult(
                distance_m=float(summary["distance"]),
                duration_s=float(summary["duration"]) if summary.get("duration") is not None else None,
                path=[{"lat": float(c[1]), "lon": float(c[0])} for c in coords],
            )
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise OrsError(f"неожиданный ответ ORS ({type(e).__name__})") from e


def compute_pair(
    a: tuple[float, float], b: tuple[float, float], client: Optional[OrsClient] = None
) -> PairResult:
    """Пешеходное расстояние/длительность/путь между точками (lat, lon); ключ из settings."""
    return (client or OrsClient()).route(a, b)


# ── сохранение в БД ───────────────────────────────────────────────────────────

@dataclass
class RecomputeSummary:
    computed: int = 0
    skipped: int = 0
    errors: list[dict] = None   # [{"from_node_id", "to_node_id", "error"}]

    def __post_init__(self) -> None:
        if self.errors is None:
            self.errors = []

    def as_dict(self) -> dict:
        return {"computed": self.computed, "skipped": self.skipped, "errors": self.errors}


def gps_exit_pairs(db: Session) -> list[tuple[NavNode, NavNode]]:
    """Все пары exit-узлов с GPS на РАЗНЫХ планах (как рёбра в routing.build_graph), по возрастанию id."""
    exits = (
        db.query(NavNode)
        .filter(NavNode.node_type == "exit", NavNode.lat.isnot(None), NavNode.lon.isnot(None))
        .order_by(NavNode.id)
        .all()
    )
    return [
        (exits[i], exits[j])
        for i in range(len(exits))
        for j in range(i + 1, len(exits))
        if exits[i].plan_id != exits[j].plan_id
    ]


def recompute_all(
    db: Session,
    force: bool = False,
    pairs: Optional[Iterable[tuple[int, int]]] = None,
    *,
    client: Optional[OrsClient] = None,
) -> RecomputeSummary:
    """
    Посчитать (или пересчитать) уличные переходы через ORS и записать в outdoor_link.

    pairs — ограничить заданными парами id узлов (порядок внутри пары не важен; пары, не
    являющиеся парами GPS-выходов разных планов, считаются ошибкой). Ссылки с source='manual'
    пропускаются, если не force. blocked существующей ссылки сохраняется. Каждая пара
    коммитится отдельно (с bump content_revision обеих структур), поэтому прерванный прогон
    не теряет уже посчитанное. OrsNotConfigured, если ключа нет.
    """
    client = client or OrsClient()
    summary = RecomputeSummary()

    all_pairs = {(min(a.id, b.id), max(a.id, b.id)): (a, b) for a, b in gps_exit_pairs(db)}
    if pairs is None:
        wanted = sorted(all_pairs)
    else:
        wanted = []
        for p in pairs:
            key = (min(p), max(p))
            if key in all_pairs:
                if key not in wanted:
                    wanted.append(key)
            else:
                summary.errors.append({
                    "from_node_id": key[0], "to_node_id": key[1],
                    "error": "не пара выходов с GPS на разных планах",
                })

    existing = {(l.from_node_id, l.to_node_id): l for l in db.query(OutdoorLink).all()}
    for key in wanted:
        link = existing.get(key)
        if link is not None and link.source == SOURCE_MANUAL and not force:
            summary.skipped += 1
            continue
        a, b = all_pairs[key]   # a.id < b.id
        try:
            res = client.route((a.lat, a.lon), (b.lat, b.lon))
        except OrsError as e:
            log.warning("outdoor_link %s-%s: %s", key[0], key[1], e)
            summary.errors.append({"from_node_id": key[0], "to_node_id": key[1], "error": str(e)})
            continue
        if link is None:
            link = OutdoorLink(from_node_id=key[0], to_node_id=key[1])
            db.add(link)
            existing[key] = link
        link.distance_m = res.distance_m
        link.duration_s = res.duration_s
        link.path = res.path
        link.source = SOURCE_ORS
        link.updated_at = datetime.now(timezone.utc)
        bump_for_nodes(db, key)
        db.commit()
        summary.computed += 1
    return summary


def link_structure_ids(db: Session, link: OutdoorLink) -> set[int]:
    rows = (
        db.query(Floor.structure_id)
        .join(Plan, Plan.floor_id == Floor.id)
        .join(NavNode, NavNode.plan_id == Plan.id)
        .filter(NavNode.id.in_([link.from_node_id, link.to_node_id]))
        .all()
    )
    return {r[0] for r in rows}


# ── сохранение ссылок при пересоздании узлов плана (PUT /admin/plans/{id}/graph) ─────────────
#
# save_plan_graph удаляет и вставляет узлы плана заново, id меняются, а outdoor_link каскадно
# удаляется вместе с узлом. Поэтому перед удалением ссылки снимаются в память вместе с «ключом»
# своего узла (имя + координаты), а после вставки узлов привязываются к новым exit-узлам с тем же
# ключом. Не нашёлся узел (удалён, сдвинут далеко, перестал быть exit/потерял GPS) — ссылка
# выбывает: её геометрия относилась к другой точке.

SAME_POINT_M = 2.0       # тот же выход, даже если его переименовали
MOVED_SAME_NAME_M = 15.0  # тот же выход (по имени), чуть сдвинутый на плане/в GPS


@dataclass
class SavedLink:
    from_node_id: int
    to_node_id: int
    distance_m: float
    duration_s: Optional[float]
    path: Optional[list]
    source: str
    blocked: bool
    # id → (name, lat, lon) для концов, лежащих на пересоздаваемом плане
    own_keys: dict


def snapshot_links(db: Session, own_node_ids: Iterable[int]) -> list[SavedLink]:
    own = set(own_node_ids)
    if not own:
        return []
    links = (
        db.query(OutdoorLink)
        .filter(OutdoorLink.from_node_id.in_(own) | OutdoorLink.to_node_id.in_(own))
        .order_by(OutdoorLink.id)
        .all()
    )
    keys = {
        n.id: (n.name, n.lat, n.lon)
        for n in db.query(NavNode).filter(NavNode.id.in_(own)).all()
    }
    return [
        SavedLink(
            l.from_node_id, l.to_node_id, l.distance_m, l.duration_s, l.path, l.source, l.blocked,
            {i: keys[i] for i in (l.from_node_id, l.to_node_id) if i in own and i in keys},
        )
        for l in links
    ]


def _norm(name: Optional[str]) -> str:
    return (name or "").strip().casefold()


def match_new_nodes(
    saved: list[SavedLink], new_exits: list[tuple[int, Optional[str], float, float]]
) -> dict[int, int]:
    """
    old node id → new node id для концов сохранённых ссылок. new_exits — [(id, name, lat, lon)]
    новых exit-узлов с GPS. Сначала тот же выход по имени в радиусе MOVED_SAME_NAME_M (ближайший),
    затем по месту (SAME_POINT_M) при смене имени; новый узел достаётся одному старому.
    """
    old: dict[int, tuple] = {}
    for s in saved:
        old.update(s.own_keys)
    pairs = []   # (dist, priority, old_id, new_id)
    for oid, (oname, olat, olon) in sorted(old.items()):
        if olat is None or olon is None:
            continue
        for nid, nname, nlat, nlon in new_exits:
            d = haversine_m(olat, olon, nlat, nlon)
            if _norm(oname) and _norm(oname) == _norm(nname) and d <= MOVED_SAME_NAME_M:
                pairs.append((0, d, oid, nid))
            elif d <= SAME_POINT_M:
                pairs.append((1, d, oid, nid))
    mapping: dict[int, int] = {}
    used: set[int] = set()
    for _, _, oid, nid in sorted(pairs):
        if oid not in mapping and nid not in used:
            mapping[oid] = nid
            used.add(nid)
    return mapping


def restore_links(
    db: Session, saved: list[SavedLink], new_exits: list[tuple[int, Optional[str], float, float]]
) -> tuple[int, int]:
    """Пересоздать ссылки на новых узлах. Возвращает (восстановлено, потеряно)."""
    mapping = match_new_nodes(saved, new_exits)
    restored = lost = 0
    taken: set[tuple[int, int]] = set()
    for s in saved:
        a = mapping.get(s.from_node_id) if s.from_node_id in s.own_keys else s.from_node_id
        b = mapping.get(s.to_node_id) if s.to_node_id in s.own_keys else s.to_node_id
        if a is None or b is None or a == b or (min(a, b), max(a, b)) in taken:
            lost += 1
            continue
        path = s.path
        if a > b:   # порядок id поменялся: хранимая пара нормализована, путь идёт от меньшего id
            a, b = b, a
            path = list(reversed(path)) if path else path
        taken.add((a, b))
        db.add(OutdoorLink(
            from_node_id=a, to_node_id=b, distance_m=s.distance_m, duration_s=s.duration_s,
            path=path, source=s.source, blocked=s.blocked,
        ))
        restored += 1
    return restored, lost
