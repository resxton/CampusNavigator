#!/usr/bin/env bash
#
# Резервная копия боевого стека vkrb: база (pg_dump) + картинки планов (бакет MinIO).
#   $BACKUP_DIR/vkrb_<время>.sql.gz         — дамп PostgreSQL
#   $BACKUP_DIR/vkrb_minio_<время>.tar.gz   — все объекты бакета + _manifest.json (размеры, etag, md5)
# Старше RETAIN_DAYS удаляются. Проверка восстановления — scripts/verify_backup.sh, расписание —
# scripts/install_backup_schedule.sh, как восстанавливать — scripts/BACKUP.md.
#
# Нужен запущенный docker со стеком vkrb. При сбое выводит ошибку (и показывает уведомление macOS, если
# задан NOTIFY=1 — так делает расписание).
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONTAINER="${CONTAINER:-vkrb-db-1}"
API_CONTAINER="${API_CONTAINER:-vkrb-api-1}"
DB_NAME="${DB_NAME:-vkrb}"
DB_USER="${DB_USER:-postgres}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/vkrb}"
RETAIN_DAYS="${RETAIN_DAYS:-14}"

ts() { date '+%Y-%m-%d %H:%M:%S'; }
fail() {
  echo "[$(ts)] ❌ $*" >&2
  if [[ "${NOTIFY:-0}" == "1" ]] && command -v osascript >/dev/null; then
    osascript -e "display notification \"$*\" with title \"Бэкап VKRB не выполнен\"" >/dev/null 2>&1 || true
  fi
  exit 1
}

mkdir -p "$BACKUP_DIR"
docker info >/dev/null 2>&1 || fail "docker не запущен"
for c in "$CONTAINER" "$API_CONTAINER"; do
  [[ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" == "true" ]] || fail "контейнер $c не запущен"
done

stamp=$(date +%Y%m%d_%H%M%S)
db_out="$BACKUP_DIR/vkrb_${stamp}.sql.gz"
minio_out="$BACKUP_DIR/vkrb_minio_${stamp}.tar.gz"

echo "[$(ts)] база → $db_out"
# pg_dump внутри контейнера, поток через stdout. pipefail: ошибка pg_dump не прячется за gzip.
if ! docker exec -i "$CONTAINER" pg_dump -U "$DB_USER" -d "$DB_NAME" --clean --if-exists | gzip -9 > "$db_out"; then
  rm -f "$db_out"; fail "pg_dump не удался"
fi
gzip -t "$db_out" || { rm -f "$db_out"; fail "дамп базы повреждён"; }

echo "[$(ts)] картинки (MinIO) → $minio_out"
summary="$(docker exec -i -w /app "$API_CONTAINER" python -c "$(cat "$HERE/minio_archive.py")" dump 2>&1 >"$minio_out" | tail -1)" || {
  rm -f "$minio_out"; fail "архив MinIO не создан: $summary"
}
gzip -t "$minio_out" || { rm -f "$minio_out"; fail "архив MinIO повреждён"; }

echo "[$(ts)] ✅ готово — база $(du -h "$db_out" | cut -f1), картинки $(du -h "$minio_out" | cut -f1) ($summary)"

# Ротация (закреплённые дампы для тестов лежат в ~/backups/vkrb-fixtures и сюда не попадают)
deleted=$(find "$BACKUP_DIR" -maxdepth 1 \( -name 'vkrb_*.sql.gz' -o -name 'vkrb_minio_*.tar.gz' \) -type f -mtime +"$RETAIN_DAYS" -delete -print | wc -l | tr -d ' ')
if [[ "$deleted" -gt 0 ]]; then echo "[$(ts)] 🗑  удалено старых копий: $deleted"; fi
