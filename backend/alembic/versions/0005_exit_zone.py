"""nav_node.exit_zone: класс выхода (внутри/снаружи периметра)

'outside' — выход на улицу, 'inside' — дворовый выход внутри периметра комплекса. Уличные
рёбра соединяют только выходы одного класса. Осмысленно только для node_type='exit'; у
остальных узлов остаётся значение по умолчанию. Все существующие узлы становятся 'outside'
(поведение не меняется); классификацию боевых данных проставляют отдельно (см. README).
content_revision не меняется.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nav_node", sa.Column("exit_zone", sa.String(length=10), nullable=False, server_default="outside"))


def downgrade() -> None:
    op.drop_column("nav_node", "exit_zone")
