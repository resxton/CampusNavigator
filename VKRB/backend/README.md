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

Тесты с маркером `pg` (`tests/test_pg_integration.py`, `tests/test_outdoor_pg.py`: миграции, шахты на данных бэкапа, эквивалентность маршрутов до/после, админ-API) идут только на **одноразовом** PostgreSQL и пропускаются, если его нет. Живую БД не трогаем:

```bash
docker run -d --name vkrb-shafts-test-pg -e POSTGRES_PASSWORD=postgres -p 55432:5432 postgres:16
VKRB_TEST_BACKUP=~/backups/vkrb/<дамп>.sql.gz pytest tests/test_pg_integration.py -s
docker rm -f vkrb-shafts-test-pg
```

Корпус общих golden-кейсов пересобирается `python -m tools.gen_routing_golden`; зеркалирование в iOS-проект выключено по умолчанию (`--mirror-ios` включает). iOS использует то же Rust-ядро через UniFFI; общий корпус включает шахты, уличные связи и строгий запрет лестниц.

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

1. В HTTP-маршрутизации Rust-граф кэшируется по ревизиям структур. Python-реализация остаётся эталоном и запасным вариантом. Подробнее о кэше ниже.
2. Добавляются виртуальные рёбра:
   - **Inter-floor** (lift, stairs) — узлы одной **шахты** (`nav_node.shaft_id`) на разных этажах, все пары этажей напрямую (не цепочкой — подсказка «Поднимитесь на лифте на 9 этаж» остаётся одним шагом); стоимость 15 м × max(1, |Δуровня|). Узлы без шахты связываются по-старому: одинаковые `name` + тип + название структуры. См. «Шахты и уровни этажей».
   - **Cross-structure** (passage) — переходы между корпусами на одном этаже, стоимость 5м.
   - **Cross-building outdoor** — exit-узлы с GPS-координатами разных корпусов; стоимость = Haversine.
3. Если `avoid_stairs=True` — стоимость рёбер, касающихся `stairs`-узлов, увеличивается на 100 000.
4. **Дейкстра** возвращает путь.
5. `_build_steps` собирает человекочитаемые шаги: «Идите прямо ~12 м», «Поверните налево», «Поднимитесь на 5 этаж на лифте», «Войдите в 309».
6. Полилинии сегментов строятся через `_segment_polyline` с учётом **waypoints** на рёбрах (изгибы внутри сложных комнат).

## Блокировка при одновременной правке

Сохранение графа плана защищено оптимистичной блокировкой по версии плана (`plan.graph_revision`, миграция `0006`; рядом `graph_updated_at` и `graph_updated_by_id`).

**Контракт.**
- `GET /admin/plans/{id}/graph` и ответ `PUT` содержат `revision` (int, у нового плана 0), `updated_at` (ISO или `null`), `updated_by` («Имя Ф.», иначе email, иначе `null`).
- `PUT /admin/plans/{id}/graph` принимает необязательные `base_revision` (int) и `force` (bool, по умолчанию `false`). Строка плана читается с `SELECT ... FOR UPDATE`, поэтому одновременные PUT выстраиваются в очередь.
- `base_revision` передан, `force=false` и он не равен текущей ревизии: `409`, тело `{"detail": {"code": "graph_conflict", "message": "План уже изменён другим пользователем", "current_revision", "updated_at", "updated_by"}}`; ничего не меняется.
- Успешный PUT: `graph_revision += 1`, `graph_updated_at = now()`, `graph_updated_by_id` = текущий админ.
- `force=true` сохраняет без проверки (кнопка «Перезаписать» в редакторе).

**Что увеличивает ревизию:** только `PUT .../graph` и `POST /admin/shafts` с `node_ids` (меняет `shaft_id` узлов в обход PUT; бампаются планы затронутых узлов).
**Что не увеличивает:** создание и правку объектов, межэтажные рёбра, загрузку изображений, шахты без `node_ids`. Редактор узнаёт ревизию только из ответов GET/PUT; иначе он конфликтовал бы сам с собой (PUT и так несёт размеры, полигоны и объекты). Отдельного эндпоинта для размеров нет: смена масштаба пересчитывает координаты, а их пересчитывает только редактор, поэтому размеры сохраняются вместе с графом одним PUT.

**Совместимость.** Клиент без `base_revision` работает как раньше (проверки нет). `Structure.content_revision` (офлайн-экспорт) не затронут, `graph_revision` - отдельный счётчик. Миграция обратима, существующие планы получают ревизию 0.

## База данных

- Схема описана в `app/models/models.py` (ER-диаграммы в репозитории нет).
- Схема управляется **Alembic** (`alembic.ini`, `alembic/`, ревизии в `alembic/versions/`). `Base.metadata.create_all` и ручные `ALTER` больше не используются; старые `db/alter_v*.sql` перенесены в `db/legacy/` (исторические, не применять).
- При старте приложения (`lifespan` в `app/main.py`) вызывается `app.db.migrate.run_migrations()`: ждёт БД (30 × 2 с) и приводит схему к `head`.

### Миграции (Alembic)

Ревизии: `0001` baseline (схема на момент введения Alembic, включая `user.is_admin` и `structure.content_revision`), `0002` индексы по внешним ключам, `0003` шахты и `floor.level`, `0004` уличные переходы, `0005` `exit_zone`, `0006` блокировка графа (`plan.graph_revision`).

```bash
cd backend
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/vkrb

alembic upgrade head                              # применить все ревизии (пустая БД -> полная схема)
alembic current                                   # текущая ревизия
alembic revision --autogenerate -m "что изменили" # заготовка после правки app/models/models.py
alembic check                                     # убедиться, что модели и БД совпадают
alembic downgrade -1                              # откат на одну ревизию
```

Автогенерацию всегда читаем и правим руками (JSONB, `server_default`, имена ограничений). Данные мигрируем в самой ревизии (см. `0003`), а `structure.content_revision` миграциями **не** меняем — иначе все клиенты сочтут офлайн-пакеты устаревшими.

**Боевая БД, созданная до Alembic.** Если в БД есть таблица `structure`, но нет `alembic_version`, `run_migrations()` сам: (1) идемпотентно доводит схему до baseline (`ADD COLUMN IF NOT EXISTS` для `user.is_admin` и `structure.content_revision` — ровно то, что делал `ensure_schema()`); (2) ставит метку `0001` (`alembic stamp`), не создавая таблиц; (3) делает `upgrade head`. Если не хватает целых таблиц baseline — старт прерывается с понятной ошибкой. Вручную то же самое: `alembic stamp 0001 && alembic upgrade head` (после ручного `ADD COLUMN IF NOT EXISTS`, если колонок нет). Всегда сначала делайте бэкап ([BACKUP.md](BACKUP.md)).

### Шахты и уровни этажей

- `shaft` (`id, structure_id, kind stairs|elevator, name`, уникально по `(structure_id, kind, name)`) — вертикаль между этажами. `nav_node.shaft_id` (nullable, `ON DELETE SET NULL`) относит узел stairs/elevator к шахте; имена узлов на разных этажах могут отличаться.
- `floor.level` (float, nullable) — числовой уровень для маршрутизации: `-1` подвал, `2.1` антресоль. Если уровень не задан хотя бы у одного из двух этажей, оба берутся из названия (`routing._floor_number`, первое целое число).
- Стоимость вертикального перехода = 15 × max(1, |Δlevel|); направление (вверх/вниз) — по уровню.
- Узел без `shaft_id` и узел с `shaft_id` с одним и тем же именем **не** соединяются.
- Миграция `0003` создаёт шахту на каждую группу `(структура, тип, имя)` существующих узлов (в т. ч. из одного узла) и разбирает `floor.level` из названия этажа.
- Админ-API: `GET /admin/shafts?structure_id=`, `POST /admin/shafts` (`structure_id, kind, name, node_ids?`), `PATCH /admin/shafts/{id}` (имя), `DELETE /admin/shafts/{id}` (узлы остаются с `shaft_id = NULL`); `PUT /admin/plans/{id}/graph` принимает `nav_nodes[].shaft_id` (шахта той же структуры и того же `kind`, иначе 422); `FloorCreate/FloorUpdate/FloorOut` содержат `level`. Любая правка бампит `content_revision`.
- Офлайн-экспорт: `nav_nodes[].shaft_id` и `floors[].level` (аддитивно). Swift-порт роутера пока группирует по имени.

### Сохранение графа плана

`PUT /admin/plans/{id}/graph` сохраняет граф **по разности**, id узлов и рёбер стабильны:

- Узел: `client_id` — десятичная строка, равная id существующего узла **этого** плана (и не повторяющаяся в
  payload) → UPDATE с сохранением id (`shaft_id`/`exit_zone`, если поля не присланы, остаются; явный
  `shaft_id: null` открепляет). Иначе (UUID, чужой/несуществующий/повторный числовой id) → новый узел.
  Узлы плана, которых нет в payload, удаляются каскадом (рёбра, входы объектов, `outdoor_link`, межэтажные рёбра).
- Ребро: идентичность — неупорядоченная пара концов; существующее обновляется (`distance` пересчитывается),
  новое вставляется, отсутствующее удаляется. Рёбра на узлы других планов (ручные межэтажные,
  `/admin/cross-floor-edges`) в payload не входят и сохраняются; такие рёбра, присланные обратно, игнорируются.
- Входы объектов (`ObjectEntryNode`) для узлов плана соответствуют ровно `object_polygons[].nav_node_client_ids`.
- Эвристики (перенос `shaft_id`/`exit_zone`/уличных ссылок по имени+GPS) работают только для узлов payload, не
  сопоставленных по id (старые клиенты и скрипты без id), против удаляемых «осиротевших» узлов.
- `content_revision` растёт у структуры плана и у структур, чьи узлы связаны с удалёнными/изменёнными узлами
  (межпланные рёбра, `outdoor_link`). Ошибка валидации (422) ничего не меняет.

Эталон прежней реализации (полное пересоздание) — `tests/reference/graph_v1.py`, сравнивается в `tests/test_graph_diff_pg.py`.

### Уличные переходы

Пешеходные переходы между выходами (`exit`) разных планов: расстояние, длительность и путь по улице. Считаются **один раз** через [OpenRouteService](https://openrouteservice.org) (профиль `foot-walking`), хранятся в таблице `outdoor_link`, правятся руками и уходят в офлайн-экспорт. Маршрутизатор берёт их вместо прямой по GPS (Haversine); пара без ссылки считается по прямой, как раньше.

- **Два класса выходов** (`nav_node.exit_zone`, миграция `0005`, по умолчанию `outside`): `outside` — выход на улицу, `inside` — дворовый выход внутри периметра комплекса (ГУК). Уличные рёбра соединяют **только выходы одного класса** на разных планах; между классами рёбер нет и фолбэка тоже (из двора на улицу идут через здание, по внутренним переходам). Класс задаётся в `PUT /admin/plans/{id}/graph` (`nav_nodes[].exit_zone`); если поля нет, он переносится со старого узла (по имени + GPS, как и ссылки), новый выход без аналога — `outside`. Если после правки концы ссылки оказались в разных классах, ссылка удаляется.
- **Наружные пары** считаются через ORS (`recompute`), фолбэк без ссылки — прямая по GPS. **Внутренние пары** ORS не считает (он ведёт в обход кварталов): расстояния вводятся **вручную** (`POST /admin/outdoor-links`, GPS у таких выходов не обязателен); пока ссылки нет, маршрутизатор использует прежний фолбэк по прямой (если есть GPS), а в `GET /admin/outdoor-links/pairs` пара помечена `needs_manual`.
- Таблица `outdoor_link` (миграция `0004`): `from_node_id < to_node_id` (пара неупорядоченная, `CHECK` + `UNIQUE`), `distance_m`, `duration_s`, `path` (JSONB `[{lat, lon}, …]` от `from` к `to`), `source` (`ors` | `manual`), `blocked` (по умолчанию `false`), `updated_at`. Удаление узла каскадно удаляет ссылку.
- Стоимость ребра = `distance_m`; для выходов **одного здания** добавляется штраф `SAME_BUILDING_OUTDOOR_PENALTY` (80 м, «лучше пройти внутри»). `blocked` — ребра нет совсем (на прямую не откатывается).
- Шаг-выход, после которого идёт уличный переход, получает `outdoor_path` и реальную длину в `distance_m` (без штрафа), к инструкции добавляется «(~N м по улице)». `/mobile/route` и `/mobile/offline/export` (поле `outdoor_links`: ссылки, у которых хотя бы один конец — выход этой структуры) расширены аддитивно.
- Любая правка бампит `content_revision` структур обоих концов, поэтому версия офлайн-пакета меняется.

**Как посчитать.** Задать ключ (см. ниже), затем `POST /admin/outdoor-links/recompute` с телом `{"force": false, "pairs": [[узел_a, узел_b], …]}` (`pairs` необязателен — по умолчанию все пары наружных GPS-выходов на разных планах). Ответ: `{computed, skipped, manual_only, errors[]}` (`manual_only` — внутренние пары: «внутренние — только вручную», ORS для них не вызывается). Ссылки с `source=manual` пропускаются без `force`; `blocked` существующей ссылки пересчёт сохраняет. Запрос синхронный, запросы к ORS идут не чаще 30 в минуту (≈2 с на пару: 25 пар ≈ минута — следите за таймаутом nginx/клиента, при необходимости считайте пачками через `pairs`). Без ключа ответ `503 ORS_API_KEY не задан`.

**Как править.** `POST /admin/outdoor-links` (`{from_node_id, to_node_id, distance_m, duration_s?}`) — ручное создание/обновление (`source=manual`; оба узла `exit`, один класс, разные планы, иначе 422; `201` создано, `200` обновлено). `GET /admin/outdoor-links/pairs[?missing_only=true]` — ВСЕ допустимые пары (в т. ч. без ссылок; межклассовых нет) с `zone`, `needs_manual`, текущей ссылкой — что осталось заполнить. `GET /admin/outdoor-links` (`zone`, `needs_manual`, `exit_zone` обоих концов, имена узлов и структур, `distance_m`, `duration_s`, `straight_distance_m` для сравнения, `source`, `blocked`, `has_path`), `PATCH /admin/outdoor-links/{id}` (`{distance_m?, blocked?}` → `source=manual`; при смене расстояния `duration_s` обнуляется, `path` остаётся), `DELETE /admin/outdoor-links/{id}` (пара вернётся к прямой).

**Откуда ключ.** Только из переменной окружения `ORS_API_KEY` (`app/config.py`); в репозиторий, логи и ответы API он не попадает, из текстов ошибок вырезается. В `docker-compose.yml` он пробрасывается из `.env` (в `.env.example` пустая заглушка `ORS_API_KEY=`). Для разового расчёта вне Docker: `export ORS_API_KEY="$(cat ~/.config/vkrb/ors_api_key)"`.

**Лимиты ORS (бесплатный план).** Directions — 2000 запросов/сутки и 40/мин, Matrix — 500/сутки. Клиент использует Directions (1 запрос на пару), троттлит до 30/мин, на 429/5xx/сетевые сбои повторяет до 3 раз (учитывая `Retry-After`), таймаут 20 с. ORS «прилепляет» точку к ближайшей дороге/тропе (до 350 м) и не прибавляет этот отрезок к `distance`; выходы далеко от дорожной сети дают заниженную длину — проверяйте `straight_distance_m` и при необходимости правьте руками.

**Классификация боевых данных** (по именам, без id; заодно бампит версии структур, чтобы клиенты скачали новый экспорт):

```sql
WITH t AS (
  SELECT n.id AS nid, s.id AS sid FROM nav_node n
  JOIN plan p ON p.id = n.plan_id JOIN floor f ON f.id = p.floor_id JOIN structure s ON s.id = f.structure_id
  WHERE n.node_type = 'exit' AND n.name = 'Выход-А' AND s.name IN ('Строение 22', 'Строение 5 (Юг)')
), u AS (UPDATE nav_node SET exit_zone = 'inside' WHERE id IN (SELECT nid FROM t) RETURNING id)
UPDATE structure SET content_revision = content_revision + 1 WHERE id IN (SELECT sid FROM t);
```

**Правка графа плана.** `PUT /admin/plans/{id}/graph` пересоздаёт узлы (id меняются), поэтому ссылки снимаются до удаления и пересоздаются на новых выходах: выход считается тем же, если имя совпадает и он сдвинулся не более чем на 15 м, либо стоит на месте (≤2 м) под другим именем. Выход удалён, сдвинут дальше, потерял GPS или тип `exit` — его ссылки выбывают (пересчитайте их). Версия второго конца бампится.

## Валидация данных

Серверный отчёт о проблемах графа по всему кампусу и по плану. Он **только сообщает**: сохранение не блокирует (редактор часто содержит «работу в процессе»), существующие 422 на целостность остаются как есть. Ядро — `app/services/validation.py` (`validate(snapshot)` на датаклассах, без БД; `load_snapshot(db)` читает данные по одному запросу на таблицу). Достижимость считается по тому же графу, что и маршрутизация (`routing.build_graph`: рёбра, шахты, переходы между корпусами, уличные ссылки); источники — все узлы `exit`, если выходов в данных нет, достижимость не проверяется.

### Контракт

Обе ручки — под `get_current_admin`.

- `GET /admin/validation?structure_id=&severity=&code=` — отчёт по всем данным; фильтры необязательные, `severity` можно повторять (`?severity=error&severity=warning`).
- `GET /admin/plans/{plan_id}/validation` — проблемы плана: у которых `plan_id` равен плану ИЛИ среди узлов/помещений есть узлы/помещения этого плана (например, остров, затрагивающий план). 404 для неизвестного плана.

```json
{
  "generated_at": "2026-10-17T12:00:00Z",
  "summary": {"error": 1, "warning": 2, "info": 0},
  "issues": [{
    "code": "object_unreachable", "severity": "error|warning|info",
    "message": "...по-русски...", "hint": "как исправить | null",
    "structure_id": 4, "structure_name": "...", "building_name": "...",
    "plan_id": 12, "floor_id": 12, "floor_name": "3 этаж",
    "node_ids": [1, 2], "object_ids": [10], "x": 123.0, "y": 456.0
  }]
}
```

`x`, `y` — пиксельные координаты точки фокуса на плане (если применимо). Порядок: error → warning → info, затем структура, этаж, код. Один факт — один issue; длинные списки узлов обрезаются до `NODE_LIST_LIMIT` (30).

### Коды правил

Пороги — именованные константы в модуле (`EDGE_LONG_M = 60`, `NODE_LIST_LIMIT`, `ISLAND_NAMES_SHOWN`, `CANVAS_TOLERANCE_PX`, `POLYGON_MIN_POINTS`).

| Код | Уровень | Смысл |
| --- | --- | --- |
| `object_without_entry` | error | у помещения нет входных узлов |
| `entry_on_other_plan` | error | входной узел помещения лежит на другом плане |
| `object_unreachable` | error | ни от одного выхода нельзя дойти до входов; один issue на остров (компоненту связности) |
| `plan_without_scale` | error | у плана с узлами нет resolution / real_width / real_height |
| `edge_self_loop` | error | ребро из узла в себя |
| `edge_nonpositive_length` | error | длина или вес ребра не больше нуля |
| `outdoor_link_cross_class` | error | уличная ссылка соединяет выходы разных классов (`outside`/`inside`) |
| `isolated_node` | warning | узел без рёбер и не вход помещения |
| `stairs_without_shaft` / `elevator_without_shaft` | warning | у лестницы / лифта не указана шахта |
| `shaft_single_node` | warning | шахта из одного узла: нет пары на другом этаже |
| `shaft_same_level_nodes` | warning | два узла шахты на одном плане или этажах одного уровня |
| `exit_without_gps` | warning | выход без lat/lon, у которого есть пара для уличного перехода |
| `outdoor_link_missing` | warning | наружная пара выходов с GPS без рассчитанной ссылки (маршрут идёт по прямой) |
| `outdoor_link_needs_manual` | warning | внутренняя (дворовая) пара без ручного значения |
| `node_outside_canvas` | warning | узлы за пределами плана (`real_width × resolution`); один issue на план |
| `edge_very_long` | warning | ребро длиннее 60 м: возможно, пропущены промежуточные узлы |
| `passage_unpaired` | warning | переход без пары: имя сопоставляется точно, как в графе (регистр важен), в пределах здания |
| `polygon_too_small` | warning | контур помещения из 1–2 точек (пустой контур — норма для виртуальных помещений) |
| `duplicate_object_name` | warning | одно имя у нескольких помещений структуры (туалеты, лестницы, лифты не считаются) |
| `floor_level_duplicate` | warning | у двух этажей структуры одинаковый level |
| `floor_level_unknown` | warning | level не задан и из названия не разбирается |
| `floor_order_mismatch` | info | `sort_order` не идёт по убыванию level (1 = верхний этаж). На реальных данных sort_order — порядок создания, поэтому правило информационное |
| `plan_without_image` | info | у плана нет изображения |
| `outdoor_blocked` | info | закрытый уличный переход |
| `structure_without_exits` | info | в структуре нет ни выходов, ни переходов |
| `shaft_empty` | info | шахта не привязана ни к одному узлу |
| `test_name` | info | название содержит слово «test»/«тест» |

### CLI

Проверка данных без UI (только чтение; код возврата 1, если есть error):

```bash
cd backend
python -m tools.validate_data                                   # DATABASE_URL из окружения
python -m tools.validate_data --database-url postgresql+psycopg2://postgres:postgres@localhost:55432/vkrb \
    --severity error,warning                                    # только ошибки и предупреждения
python -m tools.validate_data --json > report.json              # формат ответа API
```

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


### Подложка редактора при смене сети

Редактор читает подложку через относительный `/mobile/plans/{id}/image`.
API передаёт файл из MinIO по внутреннему `MINIO_ENDPOINT`, поэтому смена IP
компьютера не требует изменения `.env` для подложки. Открывайте редактор по
актуальному адресу сервера (на самом сервере можно использовать `http://localhost`).
Для старых записей без `minio_object_key` остаётся редирект на `photo_url`;
при необходимости загрузите такую подложку заново.

После обновления: `docker compose up -d --build api`, затем `cd frontend && npm run build`
и обновите страницу редактора. `PUBLIC_HOST` и `PUBLIC_BASE_URL` пока используются
для прямых ссылок MinIO в остальных ответах API, в том числе для мобильных клиентов.

### Строгое исключение лестниц

`POST /mobile/route` принимает `exclude_stairs: bool` (по умолчанию `false`),
в том числе без авторизации. При `true` лестничные узлы полностью исключаются;
если пройти нельзя, ответ — HTTP 400 с `No route found between the two objects`.
Это ограничение действует и на старт/финиш, если выбрана лестница.
Профильное `avoid_stairs` сохраняет прежний смысл предпочтения, а не запрета.
Rust-движок поддерживает строгий режим с `ENGINE_VERSION >= 2`; при старой установленной
привязке сервер использует Python для строгих запросов, чтобы не потерять ограничение.


### Кэш серверного графа

`POST /mobile/route` использует один Rust Engine на SQLAlchemy Engine в каждом процессе.
Перед запросом проверяется упорядоченный набор `(Structure.id, content_revision)`;
изменение ревизии, создание или удаление структуры вызывает пересборку. Параллельные
запросы к одной версии строят граф один раз. Ключи БД — слабые ссылки, поэтому кэш
не удерживает удалённые тестовые SQLAlchemy Engine.

Зависимость маршрута открывает `REPEATABLE READ READ ONLY` до чтения профиля и точек:
ревизии, граф и метаданные читаются из одного снимка на одном подключении. Действующая
транзакция вызывающего кода остаётся без изменений и не использует общий кэш. Обычный
прямой вызов `compute_route` также сохраняет прежнее поведение без кэша.

Подписанные ссылки MinIO не хранятся в Engine: они вычисляются для планов готового
маршрута при каждом ответе. Изменения через админ-API увеличивают `content_revision`
в той же транзакции. После ручного SQL-импорта, обходящего ревизии, нужно перезапустить
API либо вызвать `routing_rust.clear_graph_cache()` во всех процессах.

### JWT и предпочтение гостевого маршрута

При запуске до миграций проверяется `JWT_SECRET_KEY`: пустое/короткое значение
(меньше 32 байт без окружающих пробелов) и `change-me-in-production` запрещены.
Секрет не выводится в ошибку; сгенерировать его можно командой `openssl rand -hex 32`.
Проверка не меняет уже настроенный ключ и не перевыпускает токены.

`POST /mobile/route` принимает необязательное `avoid_stairs`. Явное значение запроса
имеет приоритет; если поле отсутствует, используется профиль пользователя, а без
профиля — `false`. iOS передаёт один из двух режимов: предпочтение (`avoid_stairs=true`,
`exclude_stairs=false`) или строгий запрет (`avoid_stairs=false`, `exclude_stairs=true`).
Так режим одинаково работает онлайн/офлайн и не зависит от состояния авторизации.


### Подтверждённое удаление раздела локаций

Новый интерфейс использует отдельные эндпоинты (JWT администратора):

- `GET /admin/locations/{kind}/{id}/deletion-preview` — имя, количество вложенных
  записей, сведения о затронутых внешних связях и `confirmation_token`.
- `DELETE /admin/locations/{kind}/{id}` с JSON `{"confirmation_token":"..."}` — удаление
  подтверждённого состава. `kind`: `campus`, `building`, `structure` или `floor`.

Отпечаток включает содержимое записей, а не только счётчики. Перед удалением строки
повторно читаются с блокировкой. Если состав изменился, ответ 409 `deletion_changed`;
отсутствующий элемент даёт 404, отсутствие токена подтверждения — 422. До подтверждения
GET ничего не меняет. Старые DELETE в `/admin/campuses|buildings|structures|floors`
сохраняют прежнюю семантику.

Помещения удаляются явно перед каскадом планов (их FK использует RESTRICT).
Остальная ветка удаляется одной транзакцией; при конфликте выполняется rollback.
Сохранившиеся структуры, чьи входы, переходы или ссылки на шахты затронуты, получают
новую `content_revision`. После commit запускается очистка MinIO; ключ, используемый
другой записью, не удаляется. Ошибка MinIO логируется и не превращает уже совершённое
удаление БД в ошибку ответа; неочищенные файлы потребуют последующей уборки.
