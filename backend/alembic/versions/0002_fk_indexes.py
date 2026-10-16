"""индексы по внешним ключам + выравнивание имени ограничения у старых БД

PostgreSQL не индексирует FK автоматически; без индексов каскадные удаления и выборки
узлов/рёбер по плану сканируют таблицы целиком. plan.floor_id уже unique, floor.structure_id и object.plan_id — ведущие колонки уникальных
ограничений (uq_floor_structure_name, uq_object_plan_type_name), nav_edge.from_node_id
покрыт uq_nav_edge_pair (from_node_id, to_node_id), object.nav_node_id — idx_object_nav_node.

Колонка object.nav_node_id (мёртвая) намеренно сохранена.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Боевая БД создавалась alter_v7: уникальное ограничение там названо по умолчанию PG.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conname = 'object_entry_node_object_id_nav_node_id_key'
                         AND conrelid = 'object_entry_node'::regclass)
               AND NOT EXISTS (SELECT 1 FROM pg_constraint
                               WHERE conname = 'uq_object_entry_node'
                                 AND conrelid = 'object_entry_node'::regclass) THEN
                ALTER TABLE object_entry_node
                    RENAME CONSTRAINT object_entry_node_object_id_nav_node_id_key TO uq_object_entry_node;
            END IF;
        END $$;
    """)
    # IF NOT EXISTS: на старых БД часть индексов могла быть создана вручную.
    op.execute("CREATE INDEX IF NOT EXISTS ix_nav_node_plan_id ON nav_node (plan_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_nav_edge_to_node_id ON nav_edge (to_node_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_object_entry_node_nav_node_id ON object_entry_node (nav_node_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_building_campus_id ON building (campus_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_structure_building_id ON structure (building_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_object_object_type_id ON object (object_type_id)")


def downgrade() -> None:
    for name in (
        "ix_object_object_type_id", "ix_structure_building_id", "ix_building_campus_id",
        "ix_object_entry_node_nav_node_id", "ix_nav_edge_to_node_id",
        "ix_nav_node_plan_id",
    ):
        op.execute(f"DROP INDEX IF EXISTS {name}")
