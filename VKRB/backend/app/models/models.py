from datetime import datetime

from sqlalchemy import REAL, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Campus(Base):
    __tablename__ = "campus"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    minio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    buildings: Mapped[list["Building"]] = relationship(back_populates="campus", cascade="all, delete-orphan")


class Building(Base):
    __tablename__ = "building"

    id: Mapped[int] = mapped_column(primary_key=True)
    campus_id: Mapped[int] = mapped_column(ForeignKey("campus.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    minio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    campus: Mapped["Campus"] = relationship(back_populates="buildings")
    structures: Mapped[list["Structure"]] = relationship(back_populates="building", cascade="all, delete-orphan")


class Structure(Base):
    __tablename__ = "structure"

    id: Mapped[int] = mapped_column(primary_key=True)
    building_id: Mapped[int] = mapped_column(ForeignKey("building.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    minio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Растёт при любой правке, попадающей в офлайн-экспорт (см. services/structure_revision.py)
    content_revision: Mapped[int] = mapped_column(nullable=False, default=0, server_default="0")

    building: Mapped["Building"] = relationship(back_populates="structures")
    floors: Mapped[list["Floor"]] = relationship(back_populates="structure", cascade="all, delete-orphan")


class Floor(Base):
    __tablename__ = "floor"

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(ForeignKey("structure.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sort_order: Mapped[int] = mapped_column(nullable=False, default=0)
    # Числовой уровень этажа для маршрутизации (-1 подвал, 2.1 антресоль). NULL — не задан,
    # тогда номер берётся из имени регэкспом (routing._floor_number).
    level: Mapped[float | None] = mapped_column(Float, nullable=True)

    structure: Mapped["Structure"] = relationship(back_populates="floors")
    plan: Mapped["Plan | None"] = relationship(back_populates="floor", cascade="all, delete-orphan", uselist=False)

    __table_args__ = (
        UniqueConstraint("structure_id", "name", name="uq_floor_structure_name"),
    )


class Plan(Base):
    __tablename__ = "plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    floor_id: Mapped[int] = mapped_column(ForeignKey("floor.id", ondelete="CASCADE"), nullable=False, unique=True)

    title: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # Minio object key (can be null if the admin has not uploaded yet)
    minio_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    photo_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Physical dimensions (set via the floor plan editor)
    real_width: Mapped[float | None] = mapped_column(Float, nullable=True)
    real_height: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution: Mapped[float | None] = mapped_column(Float, nullable=True)  # px/m
    editor_settings: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Оптимистичная блокировка сохранения графа (PUT /admin/plans/{id}/graph): растёт только от PUT графа
    # и от привязки узлов к шахте; не путать с Structure.content_revision (офлайн-экспорт).
    graph_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    graph_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    graph_updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("user.id", ondelete="SET NULL"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    floor: Mapped["Floor"] = relationship(back_populates="plan")
    objects: Mapped[list["Object"]] = relationship(back_populates="plan", cascade="save-update", passive_deletes=True)
    nav_nodes: Mapped[list["NavNode"]] = relationship(back_populates="plan", cascade="all, delete-orphan")


class ObjectType(Base):
    __tablename__ = "object_type"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)

    objects: Mapped[list["Object"]] = relationship(back_populates="object_type", cascade="all, delete-orphan")


class Object(Base):
    __tablename__ = "object"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("plan.id", ondelete="RESTRICT"),
        nullable=False,
    )
    object_type_id: Mapped[int] = mapped_column(
        ForeignKey("object_type.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    polygon_points: Mapped[list | None] = mapped_column(JSONB, nullable=True)  # [{"x": 100, "y": 200}, ...]
    # Точка входа в объект для построения маршрута
    nav_node_id: Mapped[int | None] = mapped_column(
        ForeignKey("nav_node.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    plan: Mapped["Plan"] = relationship(back_populates="objects")
    object_type: Mapped["ObjectType"] = relationship(back_populates="objects")

    __table_args__ = (
        UniqueConstraint("plan_id", "object_type_id", "name", name="uq_object_plan_type_name"),
        # Мёртвая колонка nav_node_id оставлена ради совместимости (см. ObjectEntryNode)
        Index("idx_object_nav_node", "nav_node_id"),
    )


class ObjectEntryNode(Base):
    """Many-to-many: one Object can have multiple nav-node entry points."""

    __tablename__ = "object_entry_node"

    id:          Mapped[int] = mapped_column(primary_key=True)
    object_id:   Mapped[int] = mapped_column(ForeignKey("object.id",   ondelete="CASCADE"), nullable=False)
    nav_node_id: Mapped[int] = mapped_column(
        ForeignKey("nav_node.id", ondelete="CASCADE"), nullable=False, index=True
    )

    __table_args__ = (
        UniqueConstraint("object_id", "nav_node_id", name="uq_object_entry_node"),
    )


class Shaft(Base):
    """
    Шахта — вертикальная связь (лестница или лифт) между этажами одной структуры.
    Узлы stairs/elevator с одним shaft_id соединяются виртуальными рёбрами между всеми
    парами этажей (см. services/routing.build_graph); имена узлов на этажах могут различаться.
    """

    __tablename__ = "shaft"

    id: Mapped[int] = mapped_column(primary_key=True)
    structure_id: Mapped[int] = mapped_column(ForeignKey("structure.id", ondelete="CASCADE"), nullable=False)
    # 'stairs' | 'elevator'
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    nodes: Mapped[list["NavNode"]] = relationship(back_populates="shaft")

    __table_args__ = (
        UniqueConstraint("structure_id", "kind", "name", name="uq_shaft_structure_kind_name"),
    )


class NavNode(Base):
    """Navigation graph node — a point on the floor plan used for routing."""

    __tablename__ = "nav_node"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.id", ondelete="CASCADE"), nullable=False, index=True)
    x: Mapped[float] = mapped_column(Float, nullable=False)
    y: Mapped[float] = mapped_column(Float, nullable=False)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Тип точки: room | stairs | elevator | exit | corridor | door
    node_type: Mapped[str] = mapped_column(String(50), nullable=False, default="room")
    # REAL (float4), как в боевой БД (db/legacy/alter_v8_node_gps.sql): ~0.4 м точности достаточно
    lat: Mapped[float | None] = mapped_column(REAL, nullable=True)
    lon: Mapped[float | None] = mapped_column(REAL, nullable=True)

    # Шахта, к которой принадлежит узел stairs/elevator (NULL — старая связь по имени)
    shaft_id: Mapped[int | None] = mapped_column(
        ForeignKey("shaft.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Только для exit: 'outside' (на улицу) | 'inside' (дворовый, внутри периметра). Уличные
    # рёбра соединяют выходы одного класса (см. services/routing.build_graph).
    exit_zone: Mapped[str] = mapped_column(String(10), nullable=False, default="outside", server_default="outside")

    plan: Mapped["Plan"] = relationship(back_populates="nav_nodes")
    shaft: Mapped["Shaft | None"] = relationship(back_populates="nodes")
    edges_from: Mapped[list["NavEdge"]] = relationship(
        back_populates="from_node",
        foreign_keys="NavEdge.from_node_id",
        cascade="all, delete-orphan",
    )
    edges_to: Mapped[list["NavEdge"]] = relationship(
        back_populates="to_node",
        foreign_keys="NavEdge.to_node_id",
        cascade="all, delete-orphan",
    )


class NavEdge(Base):
    """Navigation graph edge — undirected connection between two NavNodes."""

    __tablename__ = "nav_edge"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_node_id: Mapped[int] = mapped_column(
        ForeignKey("nav_node.id", ondelete="CASCADE"), nullable=False
    )
    to_node_id: Mapped[int] = mapped_column(
        ForeignKey("nav_node.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Физическое расстояние в метрах (вычисляется из координат при сохранении, можно переопределить)
    distance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # Весовой коэффициент для алгоритма маршрутизации (1.0 = норма, >1 = медленнее/сложнее)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    # Промежуточные точки изгиба ребра в пиксельных координатах плана: [{"x": ..., "y": ...}, ...]
    waypoints: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    from_node: Mapped["NavNode"] = relationship(back_populates="edges_from", foreign_keys=[from_node_id])
    to_node: Mapped["NavNode"] = relationship(back_populates="edges_to", foreign_keys=[to_node_id])

    __table_args__ = (
        UniqueConstraint("from_node_id", "to_node_id", name="uq_nav_edge_pair"),
    )


class OutdoorLink(Base):
    """
    Пешеходный переход по улице между двумя exit-узлами с GPS (разных планов). Пара
    неупорядоченная и хранится нормализованно: from_node_id < to_node_id; path идёт от
    from к to. source: 'ors' (посчитано OpenRouteService) | 'manual' (правка руками —
    пересчёт её не трогает без force). blocked — переход закрыт, ребра в графе нет.
    """

    __tablename__ = "outdoor_link"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_node_id: Mapped[int] = mapped_column(
        ForeignKey("nav_node.id", ondelete="CASCADE"), nullable=False, index=True
    )
    to_node_id: Mapped[int] = mapped_column(
        ForeignKey("nav_node.id", ondelete="CASCADE"), nullable=False, index=True
    )
    distance_m: Mapped[float] = mapped_column(Float, nullable=False)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    # [{"lat": ..., "lon": ...}, ...] от from к to
    path: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="ors")
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    from_node: Mapped["NavNode"] = relationship(foreign_keys=[from_node_id])
    to_node: Mapped["NavNode"] = relationship(foreign_keys=[to_node_id])

    __table_args__ = (
        UniqueConstraint("from_node_id", "to_node_id", name="uq_outdoor_link_pair"),
        CheckConstraint("from_node_id < to_node_id", name="ck_outdoor_link_ordered"),
    )


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    avoid_stairs: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Grants access to /admin/*. Never settable from a client-facing endpoint
    # (register/update-profile) — only via direct DB access.
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ScheduleClass(Base):
    """
    One recurring пара (weekday + time slot + week parity). Global for now — not tied to
    a User — see NavigatorPrototype/OFFLINE.md and the schedule-integration planning
    discussion: the target version pulls a per-account timetable from the university's own
    server; this is the mock/prototype phase, one shared schedule for everyone.

    weekday/slot_index/parity/type wire values are shared verbatim with the iOS app's
    Domain/Models/Schedule.swift (mondayBasedWeekday 1..6, ScheduleTimeSlots.all index,
    WeekParity/ClassType raw values) — keep the two in sync if either changes.
    """

    __tablename__ = "schedule_class"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 1 = Monday … 6 = Saturday (no Sunday classes)
    weekday: Mapped[int] = mapped_column(nullable=False)
    # Index into the 7 fixed daily time slots (8:30, 10:10, 12:25, 14:05, 15:55, 17:35, 19:15)
    slot_index: Mapped[int] = mapped_column(nullable=False)
    # "numerator" | "denominator" | "both" — числитель/знаменатель/каждую неделю
    parity: Mapped[str] = mapped_column(String(20), nullable=False)
    # "lecture" | "seminar" | "lab"
    type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Optional — some entries genuinely have no assigned teacher yet ("не указан"),
    # matches NavigatorPrototype's ScheduledClass.teacher: String?
    teacher: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Free text, matched against Object.name client-side at route time — intentionally not
    # a foreign key, since a room can be empty (TBD/online) or not exist as a mapped Object
    # yet without blocking the schedule entry itself.
    room: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

