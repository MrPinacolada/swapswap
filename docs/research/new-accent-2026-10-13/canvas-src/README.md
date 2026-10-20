# Исходники холста «SWAP: новый акцент»

Холст: https://claude.ai/artifact/JZ9JRCV3qt6w1EXLJQh4c8 (тип Design). Источник правды — опубликованный холст:
любой файл читается обратно с него. Здесь копия на 20.10.2026 (версия 90: правки владельца по входу и «Сегодня»), перенесена из `/private/tmp`
(macOS чистит его раз в три дня; 19.10 так пропали `build_wvar.py`, `flow4.py`, `build_wait1.py`,
`build_onb.py`, восстановлены заглушками первые два).

- `swapnew/project/` — артборды (`*.dc.html`), `canvas.json` (позиции и порядок досок), картинки
  (`img/` магазины, `mood/` доски и карточки анкеты).
- `tools/` — сборщики. Живые цепочки: `build_stylist.py` → `build_style.py` → `build_push.py` (каждому
  аргумент `swapnew`; запускать из этой папки, деревья пересчитывают позиции от предыдущего). `build_feed.py` и
  `build_profile.py` требуют утерянные модули (`build_onb.py`, `build_wait1.py`): их экраны правятся точечно
  по готовым `.dc.html`. `canvas.v51.json` — база холста до лент и профиля (для истории).
- `tools/preview.py <artboard> <png>` — локальный рендер в Chrome headless; `blobmap.json` сопоставляет
  `/_blob/<id>` локальным файлам (часть потеряна, тогда картинка серая).
- Публикация: Artifact publish с `root=swapnew`, `file_path=project/canvas.json`, изменённые файлы в `files`.
