#!/usr/bin/env bash
# Рендер иконок Ionicons (тот же набор, что в приложении) в прозрачные PNG для слайдов.
# Все недостающие иконки рисуются ОДНИМ запуском Chrome (полоса 256×256 на иконку) и режутся sips.
# Использование: ./icons.sh   → img/icons/<name>.<hex>.png
set -euo pipefail
cd "$(dirname "$0")"
MOBILE="$(cd ../../mobile && pwd)"
FONT="$MOBILE/node_modules/@expo/vector-icons/build/vendor/react-native-vector-icons/Fonts/Ionicons.ttf"
GLYPHS="$MOBILE/node_modules/@expo/vector-icons/build/vendor/react-native-vector-icons/glyphmaps/Ionicons.json"
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT=img/icons
mkdir -p "$OUT"
PROFILE="$(mktemp -d)"
trap 'rm -rf "$PROFILE" "$OUT/_strip.html"' EXIT

# пары «имя:цвет» из content.json (поля icon / icon_color), только недостающие
PAIRS=()
while IFS= read -r line; do [ -n "$line" ] && PAIRS+=("$line"); done < <(node -e '
const fs = require("fs");
const c = require("./content.json");
const seen = new Set();
const walk = (o) => {
  if (!o || typeof o !== "object") return;
  if (o.icon) seen.add(o.icon + ":" + (o.icon_color || c.theme.primary));
  for (const v of Object.values(o)) walk(v);
};
walk(c.slides);
for (const p of seen) { const [n, col] = p.split(":"); if (!fs.existsSync(`img/icons/${n}.${col}.png`)) console.log(p); }
')
if [ "${#PAIRS[@]}" -eq 0 ]; then echo "все иконки на месте"; exit 0; fi

CELLS=""
for pair in "${PAIRS[@]}"; do
  name="${pair%%:*}"; color="${pair##*:}"
  code=$(node -e "const g=require('$GLYPHS'); const v=g['$name']; if(!v){console.error('no glyph: $name'); process.exit(1)} console.log(v.toString(16))")
  CELLS="$CELLS<div style=\"color:#$color\">&#x$code;</div>"
done
# Первая ячейка пустая: sips трактует cropOffset 0 0 как «не задан» и режет из центра.
N=$(( ${#PAIRS[@]} + 1 ))
printf '<html><head><style>@font-face{font-family:Ion;src:url("file://%s")}html,body{margin:0;background:transparent}body{display:flex}div{font-family:Ion;font-size:224px;line-height:256px;width:256px;height:256px;text-align:center;flex:none}</style></head><body><div></div>%s</body></html>' "$FONT" "$CELLS" > "$OUT/_strip.html"
# Chrome 152 в headless-режиме иногда не выходит после скриншота: запускаем в фоне, ждём файл, убиваем.
rm -f "$OUT/_strip.png"
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --no-first-run --no-default-browser-check \
  --user-data-dir="$PROFILE" --default-background-color=00000000 --window-size=$((256 * N)),256 \
  --screenshot="$OUT/_strip.png" "file://$(pwd)/$OUT/_strip.html" >/dev/null 2>&1 &
CHROME_PID=$!
for _ in $(seq 1 60); do
  if [ -s "$OUT/_strip.png" ]; then sleep 1; break; fi
  sleep 1
done
kill "$CHROME_PID" 2>/dev/null || true
wait "$CHROME_PID" 2>/dev/null || true
[ -s "$OUT/_strip.png" ] || { echo "Chrome не отдал скриншот" >&2; exit 1; }
i=1
for pair in "${PAIRS[@]}"; do
  name="${pair%%:*}"; color="${pair##*:}"
  sips -c 256 256 --cropOffset 0 $((i * 256)) "$OUT/_strip.png" --out "$OUT/$name.$color.png" >/dev/null
  echo "$OUT/$name.$color.png"
  i=$((i + 1))
done
