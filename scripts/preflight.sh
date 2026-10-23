#!/usr/bin/env bash
# SWAP preflight — «ничего не сломалось?» одной командой.
#
# HARD RULE (owner, 2026-07-30): любой OTA и любая правка бэка с логикой едут ТОЛЬКО после
# зелёного прогона. Исключение — правки, где меняется только текст и нет изменений логики.
#
#   ./scripts/preflight.sh              # бэк + мобилка + лендинг + админка (~2-4 мин)
#   ./scripts/preflight.sh --ota        # то же + сборка и проверка JS-бандла (~+3-5 мин)
#   ./scripts/preflight.sh --backend    # только бэк (правка бэка — этого достаточно)
#   ./scripts/preflight.sh --mobile --ota   # перед публикацией OTA
#
# Скрипт НИЧЕГО не чинит, не коммитит и не публикует: только проверяет. Прогоняет всё до конца
# (не останавливается на первой красной), в конце — сводка и ненулевой код выхода при провале.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# ── вывод ─────────────────────────────────────────────────────────────────────
if [ -t 1 ]; then R=$'\033[31m'; G=$'\033[32m'; Y=$'\033[33m'; B=$'\033[1m'; N=$'\033[0m'
else R=""; G=""; Y=""; B=""; N=""; fi

PASSED=(); FAILED=(); SKIPPED=()
LOGDIR="$(mktemp -d)"
trap 'rm -rf "$LOGDIR"' EXIT

section() { printf '\n%s── %s %s\n' "$B" "$1" "$N"; }

# printf '%-38s' считает БАЙТЫ, а имена проверок кириллические → колонка разъезжается вдвое.
pad() { local n=$((38 - ${#1})); printf '  %s%*s' "$1" $((n > 0 ? n : 1)) ''; }

# run <имя> <рабочая директория> <команда...>
run() {
  local name="$1" dir="$2"; shift 2
  local log="$LOGDIR/${name//[^a-zA-Z0-9]/_}.log"
  pad "$name"
  local start; start=$SECONDS
  if (cd "$dir" && "$@") >"$log" 2>&1; then
    printf '%s✓%s  %ss\n' "$G" "$N" "$((SECONDS - start))"
    PASSED+=("$name")
  else
    printf '%s✗%s  %ss\n' "$R" "$N" "$((SECONDS - start))"
    FAILED+=("$name")
    echo "${Y}    ── последние строки вывода ──${N}"
    tail -n 25 "$log" | sed 's/^/    /'
    trap - EXIT  # снимаем уборку: лог провалившейся проверки нужен ПОСЛЕ выхода
    echo "${Y}    ── полный лог: $log (сохранён, не удаляется) ──${N}"
  fi
}

skip() { pad "$1"; printf '%s—  %s%s\n' "$Y" "$2" "$N"; SKIPPED+=("$1: $2"); }

# ── аргументы ─────────────────────────────────────────────────────────────────
DO_BACKEND=0 DO_MOBILE=0 DO_LANDING=0 DO_ADMIN=0 DO_OTA=0 EXPLICIT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --backend) DO_BACKEND=1; EXPLICIT=1 ;;
    --mobile)  DO_MOBILE=1;  EXPLICIT=1 ;;
    --landing) DO_LANDING=1; EXPLICIT=1 ;;
    --admin)   DO_ADMIN=1;   EXPLICIT=1 ;;
    --ota)     DO_OTA=1; DO_MOBILE=1; EXPLICIT=1 ;;
    --all)     DO_BACKEND=1; DO_MOBILE=1; DO_LANDING=1; DO_ADMIN=1; DO_OTA=1; EXPLICIT=1 ;;
    -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Неизвестный флаг: $1 (--help)"; exit 2 ;;
  esac
  shift
done
[ "$EXPLICIT" = 0 ] && { DO_BACKEND=1; DO_MOBILE=1; DO_LANDING=1; DO_ADMIN=1; }

echo "${B}SWAP preflight${N}  ·  $(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')  ·  $(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo '?')"
if [ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null)" ]; then
  echo "${Y}несохранённые изменения в рабочем дереве — проверяется то, что на диске${N}"
fi

# ── BACKEND ───────────────────────────────────────────────────────────────────
if [ "$DO_BACKEND" = 1 ]; then
  section "Бэкенд (backend/)"

  if command -v uv >/dev/null 2>&1; then
    PY=(uv run)
  elif [ -x backend/.venv/bin/python ]; then
    PY=(./.venv/bin/python -m)
  else
    PY=()
  fi

  if [ ${#PY[@]} -eq 0 ]; then
    skip "бэкенд целиком" "нет ни uv, ни backend/.venv — поставь uv (brew install uv)"
  else
    run "ruff (стиль и мёртвый код)"   backend "${PY[@]}" ruff check .
    run "mypy (типы)"                  backend "${PY[@]}" mypy app
    run "alembic: одна голова"         backend bash -c '
        heads=$('"${PY[*]}"' alembic heads 2>/dev/null | grep -c "(head)")
        [ "$heads" = 1 ] || { echo "голов миграций: $heads (должна быть 1 — иначе апгрейд на проде упадёт)"; exit 1; }'

    # Тестам нужен ЖИВОЙ Postgres (advisory-локи и ON CONFLICT в журнале баллов SQLite не изобразит)
    # и Valkey. Без них молча «зелёный» прогон был бы обманом, поэтому это провал, а не пропуск.
    DB_URL="${TEST_DATABASE_URL:-postgresql+asyncpg://bob@localhost:5432/swap_test}"
    if ! (exec 3<>/dev/tcp/127.0.0.1/5432) 2>/dev/null; then
      skip "pytest" "Postgres на 5432 не отвечает → docker compose -f docker-compose.dev.yml up -d"
    elif ! (exec 3<>/dev/tcp/127.0.0.1/6379) 2>/dev/null; then
      skip "pytest" "Valkey на 6379 не отвечает → docker compose -f docker-compose.dev.yml up -d"
    else
      # База под тесты пересоздаётся КАЖДЫЙ прогон. Схему строит сама фикстура, но каждый тест
      # делает TRUNCATE … RESTART IDENTITY, а это новые relfilenode у ~300 таблиц, индексов и
      # последовательностей: системные каталоги пухнут (2026-10-08: индексы pg_class 6 МБ при
      # куче 344 КБ, прогон 1882 с вместо ~300; на свежей базе setup теста 0.5 с вместо 1–7 с).
      # Autovacuum чистит кучу, но не ужимает индексы, так что лечит только новая база.
      # Чужая TEST_DATABASE_URL — чужая база, её не трогаем.
      if [ -z "${TEST_DATABASE_URL:-}" ] && command -v psql >/dev/null 2>&1; then
        psql -h localhost -d postgres -qc 'DROP DATABASE IF EXISTS swap_test WITH (FORCE)' >/dev/null 2>&1
        psql -h localhost -d postgres -qc 'CREATE DATABASE swap_test' >/dev/null 2>&1
      fi
      # Тестам — своя база Valkey (9), а не dev-овская 0: там живут ключи dev-приложения, и
      # уборка между тестами перебирала их все (см. `_clear_rate_limits` в conftest.py), а
      # тесты роняли бы кэши живого dev-бэка. Свой REDIS_URL — своя база, не трогаем.
      run "pytest (весь бэкенд)" backend env TEST_DATABASE_URL="$DB_URL" \
        REDIS_URL="${REDIS_URL:-redis://localhost:6379/9}" "${PY[@]}" pytest -q
    fi
  fi

  # Цены — единственное место, где расхождение кода и оферты стоит денег и репутации.
  run "цены: код = оферта = лендинг" . python3 scripts/check_prices.py
fi

# ── MOBILE ────────────────────────────────────────────────────────────────────
if [ "$DO_MOBILE" = 1 ]; then
  section "Мобилка (mobile/)"
  if [ ! -d mobile/node_modules ]; then
    skip "мобилка целиком" "нет mobile/node_modules → cd mobile && npm ci"
  else
    run "eslint"                mobile npm run --silent lint
    run "tsc (типы)"            mobile npm run --silent typecheck
    run "jest (юнит-тесты)"     mobile npm test --silent -- --ci

    # Зеркало CI-гейта: на iOS не должно быть НИ ОДНОГО пути к оплате (Apple 3.1.1/3.1.1(a));
    # цена ошибки — снятие приложения, поэтому проверяем и локально, до публикации.
    run "iOS: ни цен, ни кассы в бандле" mobile bash -c '
        leaks=$(grep -rn "'"'"'/billing\|confirmation_url" src --include="*.ts" --include="*.tsx" \
                | grep -v "^src/lib/payments/" || true)
        if [ -n "$leaks" ]; then echo "биллинг утёк за пределы lib/payments/:"; echo "$leaks"; exit 1; fi
        ios=$(grep -n "confirmation_url\|/billing/payments\|/billing/config" \
              src/lib/payments/index.ios.ts | grep -v "^[0-9]*: *\*" || true)
        if [ -n "$ios" ]; then echo "в iOS-стабе появились цены или касса:"; echo "$ios"; exit 1; fi'
  fi
fi

# ── LANDING / ADMIN ───────────────────────────────────────────────────────────
if [ "$DO_LANDING" = 1 ]; then
  section "Лендинг (frontend-landing/)"
  if [ ! -d frontend-landing/node_modules ]; then
    skip "лендинг" "нет node_modules → cd frontend-landing && pnpm install"
  else
    run "vue-tsc + vite build" frontend-landing pnpm --silent build
  fi
fi

if [ "$DO_ADMIN" = 1 ]; then
  section "Админка (frontend-admin/)"
  if [ ! -d frontend-admin/node_modules ]; then
    skip "админка" "нет node_modules → cd frontend-admin && npm ci"
  else
    run "vue-tsc + vite build" frontend-admin npm run --silent build
  fi
fi

# ── OTA-БАНДЛ ─────────────────────────────────────────────────────────────────
# Самая дорогая и самая нужная проверка: собирает JS ровно так, как это сделает `eas update`,
# и смотрит, что реально впеклось внутрь. Инцидент 2026-07-30: Metro отдал закэшированный
# iOS-бандл с `localhost:8000` — публикация увела бы всех iOS-юзеров в никуда.
if [ "$DO_OTA" = 1 ]; then
  section "OTA: содержимое JS-бандла"
  if [ ! -d mobile/node_modules ]; then
    skip "экспорт бандла" "нет mobile/node_modules → cd mobile && npm ci"
  else
    OUT="$LOGDIR/export"
    ENVFILE="$ROOT/mobile/.env.production"
    # Прод-набор: из mobile/.env.production, иначе — значения из docs/operations/releasing.md.
    if [ -f "$ENVFILE" ]; then
      set -a; . "$ENVFILE"; set +a
      echo "  окружение: mobile/.env.production"
    else
      export EXPO_PUBLIC_API_URL="https://api.swapswap.ru"
      export EXPO_PUBLIC_MEDIA_ORIGIN="https://uploads.swapswap.ru"
      export EXPO_PUBLIC_YANDEX_MAPKIT_KEY="${EXPO_PUBLIC_YANDEX_MAPKIT_KEY:-fd5721f9-2a4c-4319-97e1-22b95fe6a59a}"
      export EXPO_PUBLIC_APPMETRICA_API_KEY="${EXPO_PUBLIC_APPMETRICA_API_KEY:-8c561231-e407-4591-b789-bf8710b89793}"
      export EXPO_PUBLIC_WARDROBE_ENABLED="1"
      echo "  окружение: значения из docs/operations/releasing.md"
    fi
    unset EXPO_PUBLIC_DEV_TOKEN

    # mobile/.env содержит dev-значения и переопределил бы прод-набор → на время экспорта прячем.
    STASH=""
    if [ -f mobile/.env ]; then STASH="$LOGDIR/dotenv.bak"; mv mobile/.env "$STASH"; fi
    restore_env() { [ -n "$STASH" ] && [ -f "$STASH" ] && mv "$STASH" "$ROOT/mobile/.env"; }
    trap 'restore_env; rm -rf "$LOGDIR"' EXIT

    # --clear обязателен: без него Metro может вернуть бандл от прошлого окружения (инцидент выше).
    # --no-bytecode: hermes .hbc не грепается, строки упакованы.
    run "expo export (--clear, оба бандла)" mobile \
        npx expo export --platform all --clear --no-bytecode --output-dir "$OUT"

    if [ -d "$OUT" ]; then
      check_bundle() {
        local plat="$1" want_billing="$2"
        local f; f=$(find "$OUT/_expo/static/js/$plat" -name '*.js' 2>/dev/null | head -1)
        [ -n "$f" ] || { echo "бандл $plat не найден"; return 1; }
        local bad=0
        grep -q "https://api.swapswap.ru"   "$f" || { echo "$plat: НЕТ прод-API — впёкся не тот URL"; bad=1; }
        grep -q "localhost:8000"            "$f" && { echo "$plat: внутри localhost:8000 — публиковать НЕЛЬЗЯ"; bad=1; }
        grep -q "EXPO_PUBLIC_DEV_TOKEN"     "$f" && { echo "$plat: внутри dev-токен"; bad=1; }
        if [ "$want_billing" = yes ]; then
          grep -q "confirmation_url"        "$f" || { echo "$plat: пропала касса (confirmation_url) — оплата не откроется"; bad=1; }
        else
          grep -q "confirmation_url"        "$f" && { echo "$plat: КАССА В iOS-БАНДЛЕ — Apple 3.1.1/2.3.1, публиковать НЕЛЬЗЯ"; bad=1; }
          # Волна 6: экран оплаты доступа (Android) в iOS-бандл не попадает — его событие тоже.
          grep -q "client:access_cta_tap"  "$f" && { echo "$plat: ЭКРАН ОПЛАТЫ ДОСТУПА В iOS-БАНДЛЕ — публиковать НЕЛЬЗЯ"; bad=1; }
        fi
        echo "$plat: $(basename "$f")"
        return $bad
      }
      run "android: прод-URL, без dev, касса есть" . bash -c "$(declare -f check_bundle); OUT='$OUT'; check_bundle android yes"
      run "ios: прод-URL, без dev, БЕЗ кассы"      . bash -c "$(declare -f check_bundle); OUT='$OUT'; check_bundle ios no"
    fi
    restore_env; STASH=""
  fi
fi

# ── СВОДКА ────────────────────────────────────────────────────────────────────
printf '\n%s────────────────────────────────────────%s\n' "$B" "$N"
printf 'пройдено: %s%d%s' "$G" "${#PASSED[@]}" "$N"
[ "${#SKIPPED[@]}" -gt 0 ] && printf '   пропущено: %s%d%s' "$Y" "${#SKIPPED[@]}" "$N"
[ "${#FAILED[@]}"  -gt 0 ] && printf '   провалено: %s%d%s' "$R" "${#FAILED[@]}" "$N"
printf '\n'

for s in "${SKIPPED[@]:-}"; do [ -n "$s" ] && printf '%s  — %s%s\n' "$Y" "$s" "$N"; done
for f in "${FAILED[@]:-}";  do [ -n "$f" ] && printf '%s  ✗ %s%s\n' "$R" "$f" "$N"; done

if [ "${#FAILED[@]}" -gt 0 ]; then
  printf '\n%sНЕ выкатывать: чинить и прогонять заново.%s\n' "$R" "$N"
  exit 1
fi
if [ "${#SKIPPED[@]}" -gt 0 ]; then
  printf '\n%sЗелёно, но часть проверок не отработала — смотри пропущенные выше.%s\n' "$Y" "$N"
  exit 0
fi
printf '\n%sВсё зелёное — можно катить.%s\n' "$G" "$N"
