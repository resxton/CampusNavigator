# VKRB Navigator — Backend

FastAPI-сервис: админка планов, мобильный API навигации, JWT-авторизация.

Базовый запуск описан в [корневом README](../README.md) — здесь только бэкенд-специфичные детали.

## Запуск без Docker

Когда нужен дебаг в IDE с горячей перезагрузкой:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Перед запуском нужен поднятый Postgres и MinIO (можно поднять только их через compose):

```bash
docker compose up -d db minio
```

И переменные окружения (или `.env`-loader):

```bash
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/vkrb
export MINIO_ENDPOINT=localhost:9000
export MINIO_PUBLIC_BASE_URL=http://localhost
export MINIO_ACCESS_KEY=minioadmin
export MINIO_SECRET_KEY=minioadmin
export MINIO_BUCKET=plans
export MINIO_USE_PRESIGNED=true
export JWT_SECRET_KEY=$(openssl rand -hex 32)

python run.py
```

API поднимется на `http://localhost:8000`, Swagger — `http://localhost:8000/docs`.

## Тесты

Golden-тесты маршрутизации (`tests/test_routing_golden.py`) не требуют Postgres и MinIO: граф строится из офлайн-экспортов в `tests/fixtures/` и сверяется с ответами живого `POST /mobile/route` (те же фикстуры использует iOS-порт).

```bash
pip install -r requirements-dev.txt
pytest
```

## Структура

```text
app/
  api/
    admin/           — /admin/* (редактор: дерево, планы, граф, объекты)
    mobile.py        — /mobile/* (мобильное приложение: tree, search, route, plan)
    auth.py          — /auth/* (register, login, me, change-password)
    deps.py          — Depends-фабрики (get_db, get_current_user, get_optional_user)
  models/            — SQLAlchemy ORM
  schemas/           — Pydantic IO-схемы
  services/
    routing.py       — Дейкстра, построение шагов и полилиний
    minio_service.py — загрузка/удаление файлов, presigned URL
    image_service.py — оптимизация PNG при загрузке (ресайз + квантизация)
    auth_service.py  — bcrypt-хеши, JWT
  db/                — engine, sessionmaker, Base
main.py              — точка входа (app = FastAPI(...))
```

## Эндпоинты

Полный актуальный список — в Swagger: [/docs](http://localhost/docs).

Группы:

| Префикс       | Назначение                                                | Авторизация                          |
| ------------- | --------------------------------------------------------- | ------------------------------------ |
| `/auth/*`     | Регистрация, логин, профиль, смена пароля                 | JWT (где нужен)                      |
| `/admin/*`    | Редактор: дерево, CRUD узлов, граф плана, объекты, фото   | JWT + `is_admin`                     |
| `/mobile/*`   | Поиск, дерево, план этажа, маршрут                        | опц. JWT (только для `avoid_stairs`) |

`/admin/*` требует Bearer-токен пользователя с `is_admin=true` (см. «Авторизация»).

### Ключевые мобильные эндпоинты

- `GET /mobile/tree` — иерархия кампусов с этажами (отсортировано: верхний этаж сверху)
- `GET /mobile/objects/search?q=...&node_type=room|toilet|exit` — поиск; возвращает и Object-ы (комнаты/туалеты), и nav-узлы (выходы) с дискриминатором `kind`
- `GET /mobile/floors/{id}/plan` — план + полигоны объектов на этаже
- `POST /mobile/route` — построить маршрут; принимает `from_object_id` или `from_node_id` (аналогично `to_*`); если JWT-токен передан и у юзера `avoid_stairs=true`, лестницы избегаются
- `GET /mobile/offline/version?structure_id=` — `{version, content_revision}`; поддерживает `ETag`/`If-None-Match` (304)
- `GET /mobile/offline/export?structure_id=` — полный офлайн-бандл структуры; `ETag` = `version`, `If-None-Match` -> 304. Помимо прежних полей: `schema_version` (формат, сейчас 1), `content_revision`, `campus_id`, `building_id`, `plan.plan_image_path`, `cross_structure_edges` + `external_nav_nodes` (рёбра через границу структуры; `nav_edges` не менялся)
- `GET /mobile/offline/manifest` — массив по всем структурам: `{structure_id, structure_name, building_id, building_name, campus_id, campus_name, version, content_revision, plan_count, images:[{plan_id, updated_at, size_bytes}]}`; `size_bytes` — MinIO stat с кэшем в памяти процесса по `(object_key, plan.updated_at)`, `null` при недоступности MinIO
- `GET /mobile/plans/{plan_id}/image` — стабильный URL картинки плана, 307 на актуальный (в т.ч. presigned) URL; 404, если картинки нет

`Structure.content_revision` увеличивается в `app/services/structure_revision.py` (`bump_*`, вызываются до `commit()` в админских хендлерах: граф/размеры плана, объекты, изображения и удаление планов, этажи, переименование структуры/здания/кампуса, межэтажные рёбра) и входит в `version` (при `content_revision = 0` `version` совпадает со старым алгоритмом).

### Алгоритм маршрута

В `services/routing.py`:

1. Загружается весь граф (`_load_graph`) — один SELECT всех `nav_node` и `nav_edge`.
2. Добавляются виртуальные рёбра:
   - **Inter-floor** (lift, stairs) — узлы с одинаковым `name` на разных этажах одной структуры, стоимость 15м.
   - **Cross-structure** (passage) — переходы между корпусами на одном этаже, стоимость 5м.
   - **Cross-building outdoor** — exit-узлы с GPS-координатами разных корпусов; стоимость = Haversine.
3. Если `avoid_stairs=True` — стоимость рёбер, касающихся `stairs`-узлов, увеличивается на 100 000.
4. **Дейкстра** возвращает путь.
5. `_build_steps` собирает человекочитаемые шаги: «Идите прямо ~12 м», «Поверните налево», «Поднимитесь на 5 этаж на лифте», «Войдите в 309».
6. Полилинии сегментов строятся через `_segment_polyline` с учётом **waypoints** на рёбрах (изгибы внутри сложных комнат).

## База данных

- Схема описана в `app/models/models.py` (ER-диаграммы в репозитории нет).
- Alembic нет. Новые таблицы создаются при старте через `Base.metadata.create_all`; новые колонки в существующих таблицах — идемпотентными `ALTER TABLE ... IF NOT EXISTS` в `ensure_schema()` (`app/main.py`) и ручными скриптами `db/alter_v*.sql`. Миграция v9 (`structure.content_revision`) выполняется автоматически при старте; вручную — `db/alter_v9_structure_revision.sql` (идемпотентна).

## MinIO

Один бакет `plans` хранит PNG планов этажей. Загрузка (`PUT /admin/plans/{id}/image`) проходит через `image_service.optimize_plan_image`:

- ресайз до 2400px по длинной стороне (LANCZOS),
- квантизация ≤256 цветов,
- PNG с максимальным zlib-сжатием.

Типичный план 3-4 MB сжимается до 300-600 KB без потери читаемости.

Ссылки на файлы — **presigned** (по умолчанию `MINIO_USE_PRESIGNED=true`). Подпись привязана к хосту, поэтому при смене `PUBLIC_HOST` нужно пересобрать `api`:

```bash
docker compose up --build api -d
```

## Авторизация

JWT через `python-jose`, пароли — `bcrypt`. Время жизни токена — 14 суток по умолчанию (`JWT_ACCESS_TOKEN_EXPIRE_MINUTES`, см. `app/config.py`). Клиент должен слать `Authorization: Bearer <token>`.

Все `/admin/*`-роутеры защищены зависимостью `get_current_admin` (`app/api/deps.py`): нужен валидный токен **и** `is_admin=true`. `/auth/register` создаёт обычного пользователя; права админа выдаются только напрямую в БД (`UPDATE "user" SET is_admin = true WHERE email = '...'`, см. [DEPLOY.md](../DEPLOY.md)). `/mobile/*` авторизации не требует.

## Бэкап БД

См. [BACKUP.md](BACKUP.md).

## Полезное

- Лог-уровень — стандартный uvicorn.info. Для дебага `LOGURU_LEVEL=DEBUG`/`uvicorn --log-level debug`.
- Принудительный сброс схемы (потеря данных!): `docker compose down -v && docker compose up -d` — `-v` удаляет volume Postgres.
- Подключиться к БД из контейнера: `docker exec -it vkrb-db-1 psql -U postgres -d vkrb`.
- Список таблиц в живом контейнере: `docker exec vkrb-db-1 psql -U postgres -d vkrb -c "\dt"`.
