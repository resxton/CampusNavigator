"""plan.graph_revision / graph_updated_at / graph_updated_by_id: оптимистичная блокировка графа

Счётчик растёт только от PUT /admin/plans/{id}/graph (и привязки узлов к шахте через POST /admin/shafts).
Существующие планы получают revision 0; данные не меняются. content_revision не меняется.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("plan", sa.Column("graph_revision", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("plan", sa.Column("graph_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("plan", sa.Column("graph_updated_by_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_plan_graph_updated_by_id_user", "plan", "user", ["graph_updated_by_id"], ["id"],
                          ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_plan_graph_updated_by_id_user", "plan", type_="foreignkey")
    op.drop_column("plan", "graph_updated_by_id")
    op.drop_column("plan", "graph_updated_at")
    op.drop_column("plan", "graph_revision")
