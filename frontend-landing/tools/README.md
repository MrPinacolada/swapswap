# tools/

## make_art.py — иллюстрации главной

PNG из концепта Claude Design (8 штук по ~3 МБ) → AVIF + WebP по нескольким ширинам, JPEG-фолбэк,
мобильные кропы и манифест `src/assets/art/art.json` с плейсхолдерами. Исходники в репо не лежат,
скрипт читает их из папки концепта. Ширины, качество и зачем каждое — в докстринге скрипта.

```bash
backend/.venv/bin/python frontend-landing/tools/make_art.py ~/Downloads/new-landing-concept/assets/art
```

Манифест читают `ArtImage.vue` и прелоад героя в `vite.config.ts`: новую картинку или ширину
добавлять только через `SPEC` в скрипте, руками файлы в `src/assets/art/` не класть.

## swap-mark.woff2 — вордмарк загрузочного кадра

Сабсет **Unbounded 800** ровно из четырёх глифов (`S`, `W`, `A`, `P`), **868 байт**. Лежит
base64-строкой прямо в `index.html` (`@font-face { font-family: 'SWAP Mark' }`), поэтому в рантайме
сам файл не нужен — он здесь, чтобы правку можно было воспроизвести, а не расшифровывать из HTML.

Зачем: вордмарк на загрузочном кадре обязан рисоваться верным шрифтом **на первом же кадре**, до
того как доедет бандл и основной шрифт. Раньше он ждал Unbounded со страховкой в 1200 мс и на
медленной сети показывался системным шрифтом (owner-фидбэк 2026-08-22).

Пересобрать (например, если сменится начертание):

```bash
python3 -m venv /tmp/ft && /tmp/ft/bin/pip install "fonttools[woff]" brotli
/tmp/ft/bin/pyftsubset \
  node_modules/@fontsource/unbounded/files/unbounded-latin-800-normal.woff2 \
  --text="SWAP" --flavor=woff2 --output-file=tools/swap-mark.woff2 \
  --layout-features='' --no-hinting --desubroutinize

base64 -i tools/swap-mark.woff2 | tr -d '\n'   # → в src=url(data:font/woff2;base64,…) в index.html
```

Держать сабсет в синхроне с `--font-display` из `src/styles/tokens.css`: если сменится семейство,
кадр загрузки и сплэш разъедутся по начертанию, и подмена перестанет быть незаметной.
