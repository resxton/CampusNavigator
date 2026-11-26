# ER-диаграмма базы данных VKRB

Источник: `backend/app/models/models.py`, схема приложения на 06.11.2026. Состояние работающей БД не проверялось. Служебная таблица Alembic не включена.

Открыть `database-er.drawio` в diagrams.net. В диаграмме PK — первичный ключ, FK — внешний ключ, UK — уникальное поле; NULL означает необязательное поле. Кратности учитывают nullable и уникальность FK.

`object.nav_node_id` — устаревшая связь для совместимости. Актуальная связь помещений с входами — M:N через `object_entry_node`. `schedule_class.room` — текст, не FK; расписание общее и не связано с пользователем.

## Ограничения и удаление

- `object_type` UNIQUE (name).
- `user` UNIQUE (email).
- `building.campus_id` → `campus.id`: ON DELETE CASCADE.
- `structure.building_id` → `building.id`: ON DELETE CASCADE.
- `floor.structure_id` → `structure.id`: ON DELETE CASCADE.
- `floor` UNIQUE (structure_id, name).
- `shaft.structure_id` → `structure.id`: ON DELETE CASCADE.
- `shaft` UNIQUE (structure_id, kind, name).
- `plan.floor_id` → `floor.id`: ON DELETE CASCADE.
- `plan.graph_updated_by_id` → `user.id`: ON DELETE SET NULL.
- `plan` UNIQUE (floor_id).
- `nav_node.plan_id` → `plan.id`: ON DELETE CASCADE.
- `nav_node.shaft_id` → `shaft.id`: ON DELETE SET NULL.
- `nav_edge.from_node_id` → `nav_node.id`: ON DELETE CASCADE.
- `nav_edge.to_node_id` → `nav_node.id`: ON DELETE CASCADE.
- `nav_edge` UNIQUE (from_node_id, to_node_id).
- `object.plan_id` → `plan.id`: ON DELETE RESTRICT.
- `object.object_type_id` → `object_type.id`: ON DELETE RESTRICT.
- `object.nav_node_id` → `nav_node.id`: ON DELETE SET NULL.
- `object` UNIQUE (plan_id, object_type_id, name).
- `outdoor_link.from_node_id` → `nav_node.id`: ON DELETE CASCADE.
- `outdoor_link.to_node_id` → `nav_node.id`: ON DELETE CASCADE.
- `outdoor_link` UNIQUE (from_node_id, to_node_id).
- `outdoor_link` CHECK (from_node_id < to_node_id).
- `object_entry_node.object_id` → `object.id`: ON DELETE CASCADE.
- `object_entry_node.nav_node_id` → `nav_node.id`: ON DELETE CASCADE.
- `object_entry_node` UNIQUE (object_id, nav_node_id).
