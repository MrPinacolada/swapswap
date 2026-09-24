#!/usr/bin/env bash
# Разовая проверка флешкола Stream Telecom (gateway.api.sc/flash/) на один номер.
# Ключи — в backend/.env.stream (gitignored): STREAM_LOGIN=..., STREAM_PASS=...
# Запуск: ./scripts/stream_flash_probe.sh 79XXXXXXXXX
# Ответ провайдера: {"result":"Success","code":"1234"} — код = последние цифры входящего номера.
set -euo pipefail

phone="${1:?usage: $0 79XXXXXXXXX}"
env_file="$(dirname "$0")/../backend/.env.stream"
[[ -f "$env_file" ]] || { echo "нет $env_file (STREAM_LOGIN / STREAM_PASS)"; exit 1; }
set -a; source "$env_file"; set +a
: "${STREAM_LOGIN:?STREAM_LOGIN не задан}" "${STREAM_PASS:?STREAM_PASS не задан}"

# POST, чтобы пароль не оседал в URL и логах прокси.
curl -sS --max-time 20 https://gateway.api.sc/flash/ \
  --data-urlencode "login=${STREAM_LOGIN}" \
  --data-urlencode "pass=${STREAM_PASS}" \
  --data-urlencode "type=flash" \
  --data-urlencode "code-gen=true" \
  --data-urlencode "phone=${phone}"
echo
