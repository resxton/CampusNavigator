#!/usr/bin/env bash
#
# Проверка, что резервные копии действительно восстанавливаются (живой стек не трогается):
#   база     : дамп заливается в ОДНОРАЗОВЫЙ postgres:16 (docker run), число строк в каждой таблице сверяется
#              с числом строк в самом дампе (блоки COPY), проверяется версия миграций alembic_version;
#   картинки : архив MinIO читается целиком, md5 и размер каждого объекта сверяются с _manifest.json,
#              etag не-multipart объектов — с md5 содержимого.
#
# Использование: scripts/verify_backup.sh [дамп.sql.gz] [архив.tar.gz]   (по умолчанию — самые свежие в $BACKUP_DIR)
#
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/vkrb}"
DUMP="${1:-$(ls -t "$BACKUP_DIR"/vkrb_2*.sql.gz 2>/dev/null | head -1 || true)}"
ARCHIVE="${2:-$(ls -t "$BACKUP_DIR"/vkrb_minio_*.tar.gz 2>/dev/null | head -1 || true)}"

ts() { date '+%Y-%m-%d %H:%M:%S'; }
CONTAINER=""
cleanup() { [[ -n "$CONTAINER" ]] && docker rm -f "$CONTAINER" >/dev/null 2>&1 || true; }
trap cleanup EXIT
fail() {
  echo "[$(ts)] ❌ $*" >&2
  if [[ "${NOTIFY:-0}" == "1" ]] && command -v osascript >/dev/null; then
    osascript -e "display notification \"$*\" with title \"Проверка бэкапа VKRB: ПРОВАЛ\"" >/dev/null 2>&1 || true
  fi
  exit 1
}

[[ -n "$DUMP" && -f "$DUMP" ]] || fail "нет дампа базы в $BACKUP_DIR"
[[ -n "$ARCHIVE" && -f "$ARCHIVE" ]] || fail "нет архива картинок в $BACKUP_DIR"
docker info >/dev/null 2>&1 || fail "docker не запущен"
echo "[$(ts)] проверяю: $(basename "$DUMP") и $(basename "$ARCHIVE")"

# ── картинки ───────────────────────────────────────────────────────────────
python3 - "$ARCHIVE" <<'PY' || fail "архив картинок не прошёл проверку"
import hashlib, json, sys, tarfile
path = sys.argv[1]
manifest, seen, bad = None, {}, []
with tarfile.open(path, "r:gz") as tar:
    for m in tar:
        if not m.isfile():
            continue
        data = tar.extractfile(m).read()
        if m.name == "_manifest.json":
            manifest = json.loads(data)
        else:
            seen[m.name] = (len(data), hashlib.md5(data).hexdigest())
if manifest is None:
    sys.exit("в архиве нет _manifest.json")
expected = manifest["objects"]
for name, meta in expected.items():
    got = seen.get(name)
    if got is None:
        bad.append(f"нет в архиве: {name}")
    elif got[0] != meta["size"] or got[1] != meta["md5"]:
        bad.append(f"размер/md5 не совпал: {name}")
    elif "-" not in meta["etag"] and meta["etag"] and meta["etag"] != got[1]:
        bad.append(f"etag не совпал с md5: {name}")
for name in seen:
    if name not in expected:
        bad.append(f"лишний файл: {name}")
if bad:
    sys.exit("; ".join(bad[:5]))
print(f"картинки: {len(seen)} объектов, {sum(s for s, _ in seen.values()) / 1e6:.1f} МБ — md5 и размеры сошлись")
PY

# ── база ───────────────────────────────────────────────────────────────────
CONTAINER="vkrb-verify-pg-$$"
docker run -d --name "$CONTAINER" -e POSTGRES_PASSWORD=postgres postgres:16 >/dev/null
for i in $(seq 1 60); do
  docker exec "$CONTAINER" pg_isready -U postgres >/dev/null 2>&1 && break
  sleep 1; [[ "$i" -eq 60 ]] && fail "postgres для проверки не поднялся"
done
docker exec "$CONTAINER" createdb -U postgres verify
if ! gunzip -c "$DUMP" | docker exec -i "$CONTAINER" psql -U postgres -d verify -q -v ON_ERROR_STOP=1 >/dev/null 2>/tmp/vkrb_verify_err.$$; then
  fail "дамп не восстанавливается: $(tail -2 /tmp/vkrb_verify_err.$$ | tr '\n' ' ')"
fi
rm -f /tmp/vkrb_verify_err.$$

# строки в блоках COPY самого дампа: «COPY public.t (...) FROM stdin;» … «\.»
expected="$(gunzip -c "$DUMP" | awk '
  /^COPY / { t=$2; n=0; inblk=1; next }
  inblk && /^\\\.$/ { print t, n; inblk=0; next }
  inblk { n++ }')"
[[ -n "$expected" ]] || fail "в дампе не найдено ни одного блока COPY"
mismatch=""; tables=0; rows=0
while read -r table n; do
  got="$(docker exec "$CONTAINER" psql -U postgres -d verify -Atc "select count(*) from $table")"
  tables=$((tables + 1)); rows=$((rows + n))
  [[ "$got" == "$n" ]] || mismatch+="$table: в дампе $n, восстановлено $got; "
done <<< "$expected"
[[ -z "$mismatch" ]] || fail "число строк не совпало: $mismatch"
rev="$(docker exec "$CONTAINER" psql -U postgres -d verify -Atc "select version_num from alembic_version" 2>/dev/null || true)"
[[ -n "$rev" ]] || fail "в восстановленной базе нет alembic_version"

echo "[$(ts)] ✅ восстановление проверено: база — $tables таблиц, $rows строк, миграции на $rev; картинки целы"
