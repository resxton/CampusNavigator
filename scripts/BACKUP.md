# Резервные копии

Что копируется: база PostgreSQL (`vkrb_<время>.sql.gz`) и все картинки планов из бакета MinIO
(`vkrb_minio_<время>.tar.gz`, внутри `_manifest.json` с размерами и md5). Каталог: `~/backups/vkrb`,
хранятся 14 дней (`RETAIN_DAYS`). Дамп для миграционных тестов лежит отдельно в `~/backups/vkrb-fixtures`
(в ротацию не попадает, содержит данные пользователей, в репозиторий не коммитить).

## Расписание
`scripts/install_backup_schedule.sh` — launchd: бэкап ежедневно в 04:00, проверка восстановления по воскресеньям
в 05:00. Нужен запущенный Docker Desktop. Журналы: `~/backups/vkrb/backup.log`, `verify.log`; при ошибке
приходит уведомление macOS. Убрать: `--remove`. Скрипты копируются в `~/.local/share/vkrb-backup`
(launchd не имеет доступа к ~/Desktop), поэтому после правки скриптов установку надо повторить.

Вручную: `scripts/backup_db.sh` (сделать копию), `scripts/verify_backup.sh [дамп] [архив]` (проверить).

## Восстановление после потери данных
Сначала остановить запись: `docker compose stop api`. Выбрать копию в `~/backups/vkrb` и сперва прогнать
`scripts/verify_backup.sh <дамп> <архив>`.

База (дамп содержит `--clean --if-exists`, пересоздаёт таблицы в `vkrb`):
```
gunzip -c ~/backups/vkrb/vkrb_<время>.sql.gz | docker exec -i vkrb-db-1 psql -U postgres -d vkrb -v ON_ERROR_STOP=1
```
Картинки (бакет указывается явно; для боевого — `plans`):
```
docker exec -i -w /app vkrb-api-1 python -c "$(cat scripts/minio_archive.py)" restore plans < ~/backups/vkrb/vkrb_minio_<время>.tar.gz
```
Затем `docker compose up -d api`. Миграции Alembic при старте приведут схему к актуальной, если дамп старее кода.

## Чего эти копии не покрывают
- Копии лежат на том же компьютере: при потере диска они пропадают вместе с данными. Время от времени копируйте
  `~/backups/vkrb` на внешний диск или в облако (это единственный по-настоящему независимый слой).
- Картинки копируются целиком каждый раз (≈36 МБ в сутки); при росте объёма стоит перейти на инкрементальную схему.
