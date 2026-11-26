#!/usr/bin/env bash
#
# Один скрипт «прогнать всё» перед коммитом/выкладкой.
#
#   backend : pytest на ОДНОРАЗОВОМ PostgreSQL 16 (docker run, не docker compose, живой стек не трогается).
#             Любой пропущенный тест = провал: PG-тесты (сохранение по разности, блокировки, миграции) раньше
#             молча пропускались без базы, и поломки в них были не видны.
#   frontend: tsc --noEmit, проверка контраста, production-сборка во временный каталог (dist не затирается).
#
# Использование:   scripts/test_all.sh [--no-backend] [--no-frontend] [--keep-db]
# Переменные:      VKRB_PYTHON       python 3.12 с зависимостями (по умолчанию backend/.venv, создаётся при первом запуске)
#                  VKRB_TEST_BACKUP  дамп БД ДО миграций для миграционных тестов (по умолчанию
#                                    ~/backups/vkrb-fixtures/premigration_20261016.sql.gz — вне каталога ротации бэкапов)
#
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_BACKEND=1; RUN_FRONTEND=1; KEEP_DB=0
for arg in "$@"; do
  case "$arg" in
    --no-backend) RUN_BACKEND=0 ;;
    --no-frontend) RUN_FRONTEND=0 ;;
    --keep-db) KEEP_DB=1 ;;
    -h|--help) sed -n '2,16p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "неизвестный аргумент: $arg" >&2; exit 2 ;;
  esac
done

log()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

CONTAINER=""
TMP_OUT=""
cleanup() {
  [[ -n "$TMP_OUT" ]] && rm -rf "$TMP_OUT"
  if [[ -n "$CONTAINER" && "$KEEP_DB" -eq 0 ]]; then docker rm -f "$CONTAINER" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT

backend() {
  command -v docker >/dev/null || fail "нужен docker (одноразовый PostgreSQL)"
  docker info >/dev/null 2>&1 || fail "docker не запущен"
  command -v psql >/dev/null || fail "нужен psql (миграционный тест заливает дамп): brew install libpq"

  local py="${VKRB_PYTHON:-$ROOT/backend/.venv/bin/python}"
  if [[ ! -x "$py" ]]; then
    command -v python3.12 >/dev/null || fail "нужен python3.12 (на 3.14 зависимости не ставятся): brew install python@3.12"
    log "создаю backend/.venv и ставлю зависимости (один раз)"
    python3.12 -m venv "$ROOT/backend/.venv"
    "$ROOT/backend/.venv/bin/pip" install -q -r "$ROOT/backend/requirements-dev.txt"
    py="$ROOT/backend/.venv/bin/python"
  fi

  # Миграционные тесты проверяют обновление СТАРОЙ базы (до шахт), поэтому нужен зафиксированный дамп,
  # а не свежий бэкап: свежий уже мигрирован, а ротация бэкапов удаляет старые файлы.
  local backup="${VKRB_TEST_BACKUP:-$HOME/backups/vkrb-fixtures/premigration_20261016.sql.gz}"
  [[ -f "$backup" ]] || fail "нет дампа до миграций: $backup (задайте VKRB_TEST_BACKUP или восстановите файл)"
  export VKRB_TEST_BACKUP="$backup"

  # Rust-ядро маршрутизации (репозиторий navcore рядом с VKRB): собираем колесо и кладём в PYTHONPATH на время тестов.
  local navcore="${NAVCORE_DIR:-$ROOT/../navcore}"
  [[ -d "$navcore/crates/navcore-py" ]] || fail "нет репозитория navcore: $navcore (задайте NAVCORE_DIR)"
  command -v cargo >/dev/null || fail "нужен cargo (Rust): brew install rust"
  local wheels; wheels="$(mktemp -d)"
  log "navcore: сборка колеса (maturin)"
  local mt="${MATURIN:-maturin}"
  command -v "$mt" >/dev/null || { "$py" -m venv "$wheels/venv" && "$wheels/venv/bin/pip" install -q maturin && mt="$wheels/venv/bin/maturin"; }
  (cd "$navcore/crates/navcore-py" && "$mt" build --release -q -o "$wheels/dist" >/dev/null) || fail "не собралось navcore"
  (cd "$wheels" && mkdir site && cd site && "$py" -m zipfile -e "$wheels"/dist/navcore-*.whl .) || fail "не распаковалось колесо navcore"
  export PYTHONPATH="$wheels/site${PYTHONPATH:+:$PYTHONPATH}"

  local port
  port="$("$py" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
  CONTAINER="vkrb-test-pg-$$"
  log "поднимаю одноразовый PostgreSQL 16 на порту $port ($CONTAINER)"
  docker run -d --name "$CONTAINER" -e POSTGRES_PASSWORD=postgres -p "127.0.0.1:$port:5432" postgres:16 >/dev/null
  local i
  for i in $(seq 1 60); do
    docker exec "$CONTAINER" pg_isready -U postgres >/dev/null 2>&1 && break
    sleep 1
    [[ "$i" -eq 60 ]] && fail "PostgreSQL не поднялся за 60 с"
  done
  export VKRB_TEST_PG_ADMIN_URL="postgresql+psycopg2://postgres:postgres@127.0.0.1:$port/postgres"

  log "backend: pytest (дамп для миграций: $(basename "$backup"))"
  local out; out="$(mktemp)"
  set +e
  (cd "$ROOT/backend" && "$py" -m pytest -q -rs 2>&1 | tee "$out")
  local code=${PIPESTATUS[0]}
  set -e
  [[ "$code" -eq 0 ]] || { rm -f "$out"; fail "pytest упал (код $code)"; }
  if grep -Eq '[0-9]+ skipped' "$out"; then
    grep -E 'SKIPPED' "$out" | head -10 || true
    rm -f "$out"; fail "есть пропущенные тесты — пропуск считается провалом (чего-то не хватает: база, psql, дамп?)"
  fi
  rm -f "$out"
  printf '\033[32m✔ backend: всё прошло, пропусков нет\033[0m\n'
}

frontend() {
  command -v npm >/dev/null || fail "нужен npm"
  cd "$ROOT/frontend"
  [[ -d node_modules ]] || { log "npm ci (один раз)"; npm ci --silent; }
  log "frontend: typecheck"; npm run -s typecheck
  log "frontend: контраст";  npm run -s check:contrast
  log "frontend: автоимена точек"; npm run -s check:naming
  log "frontend: смена строения в крошках"; npm run -s check:switch
  log "frontend: настройки плана при загрузке"; npm run -s check:settings
  log "frontend: дубли названий помещений"; npm run -s check:objects
  log "frontend: сборка (во временный каталог, dist не трогаю)"
  TMP_OUT="$(mktemp -d)"
  npx webpack --mode production --output-path "$TMP_OUT" 2>&1 | grep -E "compiled|ERROR|error" || true
  [[ -f "$TMP_OUT/main.bundle.js" ]] || fail "сборка не создала main.bundle.js"
  printf '\033[32m✔ frontend: typecheck, контраст, сборка\033[0m\n'
}

[[ "$RUN_BACKEND" -eq 1 ]] && backend
[[ "$RUN_FRONTEND" -eq 1 ]] && frontend
printf '\n\033[32m✔ ВСЁ ЗЕЛЁНОЕ\033[0m\n'
