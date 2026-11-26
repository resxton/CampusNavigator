"""уличные переходы между выходами (outdoor_link)

Пешеходные расстояния/пути между парами exit-узлов с GPS (считаются один раз через ORS,
правятся руками). Пара неупорядоченная: хранится нормализованно from_node_id < to_node_id.
Данных миграция не создаёт, content_revision не меняет.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outdoor_link",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("from_node_id", sa.Integer(), nullable=False),
        sa.Column("to_node_id", sa.Integer(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("path", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False, server_default="ors"),
        sa.Column("blocked", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["from_node_id"], ["nav_node.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_node_id"], ["nav_node.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("from_node_id", "to_node_id", name="uq_outdoor_link_pair"),
        sa.CheckConstraint("from_node_id < to_node_id", name="ck_outdoor_link_ordered"),
    )
    op.create_index("ix_outdoor_link_from_node_id", "outdoor_link", ["from_node_id"])
    op.create_index("ix_outdoor_link_to_node_id", "outdoor_link", ["to_node_id"])


def downgrade() -> None:
    op.drop_index("ix_outdoor_link_to_node_id", table_name="outdoor_link")
    op.drop_index("ix_outdoor_link_from_node_id", table_name="outdoor_link")
    op.drop_table("outdoor_link")
