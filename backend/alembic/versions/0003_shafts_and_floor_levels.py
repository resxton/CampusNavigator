"""шахты (shaft), nav_node.shaft_id и floor.level

Данные: для каждой группы (структура, тип stairs/elevator, непустое имя) создаётся шахта и
проставляется shaft_id узлам — ровно те группы, которые прежний роутер связывал по
(имя, тип, имя структуры). Floor.level разбирается из имени этажа. content_revision НЕ
меняется: офлайн-версия структуры после миграции остаётся прежней (граф маршрутизации не меняется).

Revision ID: 0003
Revises: 0002
"""
import re

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_NUMBER = re.compile(r"(-?)(\d+(?:[.,]\d+)?)")


def parse_floor_level(name: str | None) -> float | None:
    """
    Первое число в названии этажа: "2 этаж" -> 2.0, "2.1 этаж" / "2,1 этаж" -> 2.1,
    "-1 этаж" -> -1.0. Дефис считается минусом, только если стоит в начале строки или после
    не-буквы/цифры ("Этаж-2" -> 2.0, "Подвал -1" -> -1.0). Нет числа -> None.
    """
    if not name:
        return None
    m = _NUMBER.search(name)
    if not m:
        return None
    value = float(m.group(2).replace(",", "."))
    negative = m.group(1) == "-" and (m.start() == 0 or not name[m.start() - 1].isalnum())
    return -value if negative else value


def upgrade() -> None:
    op.create_table(
        "shaft",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("structure_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(["structure_id"], ["structure.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("structure_id", "kind", "name", name="uq_shaft_structure_kind_name"),
    )
    op.add_column("nav_node", sa.Column("shaft_id", sa.Integer(), nullable=True))
    op.create_foreign_key("nav_node_shaft_id_fkey", "nav_node", "shaft", ["shaft_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_nav_node_shaft_id", "nav_node", ["shaft_id"])
    op.add_column("floor", sa.Column("level", sa.Float(), nullable=True))

    # ── данные ──
    op.execute("""
        INSERT INTO shaft (structure_id, kind, name)
        SELECT DISTINCT f.structure_id, n.node_type, n.name
        FROM nav_node n
        JOIN plan p ON p.id = n.plan_id
        JOIN floor f ON f.id = p.floor_id
        WHERE n.node_type IN ('stairs', 'elevator') AND n.name IS NOT NULL AND n.name <> ''
    """)
    op.execute("""
        UPDATE nav_node n
        SET shaft_id = s.id
        FROM plan p, floor f, shaft s
        WHERE p.id = n.plan_id AND f.id = p.floor_id
          AND s.structure_id = f.structure_id AND s.kind = n.node_type AND s.name = n.name
          AND n.node_type IN ('stairs', 'elevator')
    """)
    bind = op.get_bind()
    floors = bind.execute(sa.text("SELECT id, name FROM floor")).all()
    for floor_id, name in floors:
        level = parse_floor_level(name)
        if level is not None:
            bind.execute(sa.text("UPDATE floor SET level = :l WHERE id = :i"), {"l": level, "i": floor_id})


def downgrade() -> None:
    op.drop_column("floor", "level")
    op.drop_index("ix_nav_node_shaft_id", table_name="nav_node")
    op.drop_constraint("nav_node_shaft_id_fkey", "nav_node", type_="foreignkey")
    op.drop_column("nav_node", "shaft_id")
    op.drop_table("shaft")
