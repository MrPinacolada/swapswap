# Security review 2026-09-24: ветка `shop-feed`, линия A (внешняя поверхность и чужие данные)

Объём: `git diff 98ed8a2` + рабочее дерево (на момент прогона чистое, untracked нет).
Участки: снятие фидов Admitad/GdeSlon (`app/shop/networks/*`, `app/shop/connectors/*`, `shop_sync_service`),
скачивание картинок (`shop_media*`, `shop_logo`, `wardrobe_service._shop_frame_bytes`), внешние платные
вызовы (`shop_frames` Message Batches, `packshot` fashn, `images.process_image(crop=…)`), трансграничка,
секреты сетей, партнёрские ссылки. Линия B (API/auth/CRM) и tester — отдельно.

Skill: `engineering-skills:senior-security` (STRIDE по элементам DFD, OWASP A10 SSRF / A05 / A04, A08).

Каждая находка ниже перепроверена руками: код прочитан, где можно, воспроизведено скриптом в scratchpad
(код не правился, git не трогался).

## DFD и STRIDE

Внешние сущности: сети Admitad/GdeSlon (API + YML), CDN магазинов (картинки, логотипы), Anthropic
(Batches), fashn (packshot), телефон пользователя (openURL).

| Элемент | S | T | R | I | D | E |
|---|---|---|---|---|---|---|
| Фид сети → `YmlStream`/коннекторы | TLS до сети; ссылка на YML приходит из API Admitad | содержимое фида = полудоверенное (магазин пишет названия, цены, URL) | отчёт снятия в CRM | секреты в логах (L-5) | **M-2** CPU-DoS цены/регэкспа на основном воркере; XXE/billion laughs закрыты (проверено) | — |
| Картинки CDN → `shop_media` (воркер) | — | re-encode Pillow, EXIF нет | — | ключи S3 `shop/` публичные, ПД нет | потолки байт/пикселей есть | SSRF-гард + хук на редиректы есть; **L-1** диапазоны |
| Картинка CDN → `_shop_frame_bytes` (API, в запросе) | — | — | — | — | 10 с внешней загрузки под advisory-локом | **M-1** SSRF через редирект |
| Логотип сети → resvg (воркер) | — | — | — | **M-3** чтение локальных файлов в публичный логотип | **M-3** память | — |
| Anthropic Batches | ключ в `x-api-key`, CONNECT-туннель, TLS сквозной | ответ модели строго валидируется | batch_id/usage в БД | каталог + название + магазин, ПД нет | бюджет: **L-3** гонка | **L-4** results_url |
| fashn packshot | то же | output_url под гардом, `follow_redirects=False` | usage в журнале | **M-4** пользовательское название своей вещи уходит за рубеж | квота | — |
| Уход в магазин (`/out`) | subid = sha256(access)[:16], не user_id | http(s) на сервере и на клиенте | `shop_out_clicks` без user_id | — | лимит `_limit` | open redirect нет: URL в JSON, не 30x |

## Findings

### CRITICAL
Нет.

### HIGH
Нет.

### MEDIUM

**M-1. SSRF через редирект в скачивании кадра для шкафа (в процессе API).**
`backend/app/services/wardrobe_service.py:663-664`: клиент `httpx.AsyncClient(follow_redirects=True)` без
`event_hooks`. `shop_media.download_image` проверяет только ПЕРВЫЙ URL (`url_allowed_resolved`), а редиректы
httpx проходит сам. У воркеров (`workers/shop.py:469-507, 536-543`) хук `_guard` на каждый запрос есть, здесь
его нет, хотя докстринг обещает «тем же SSRF-защищённым качальщиком».
Воспроизведено: CDN отвечает `302 → http://127.0.0.1:18777/internal-secret.png`; без хука
`download_image` вернул тело внутреннего ответа, с хуком `None`.
Сценарий: `<picture>` в фиде (пишет магазин) или открытый редирект на CDN магазина ведёт на внутренний
адрес. Любой ActiveUser жмёт «В гардероб», и API-контейнер делает GET во внутреннюю сеть Coolify. Если там
отвечают `image/*`, картинка ложится в шкаф пользователя, в остальных случаях это слепой GET.
Правка: вынести хук в `shop_media` и использовать его везде:
```python
async with httpx.AsyncClient(timeout=_SHOP_FRAME_TIMEOUT_SEC, follow_redirects=True,
                             event_hooks={"request": [shop_media.guard_request]}) as client:
```
(где `guard_request` = нынешний `_guard` из `workers/shop.py`), тест с `MockTransport` на 302 → 127.0.0.1.

**M-2. Числа и текст фида вешают основной воркер (цикл событий).**
Снятие (`shop_sync_store`) идёт на ОСНОВНОМ воркере вместе с модерацией и истечением сделок. Разбор синхронный,
без `to_thread`, и arq-таймаут CPU-цикл не прерывает.
- `backend/app/shop/networks/base.py:102-112` `parse_money`: `Decimal(...).to_integral_value()` без ограничений.
  Замер: `"1e100000"` 0,19 с, `"1e1000000"` 20 с, рост квадратичный, так что `"1e9999999"` в одном `<price>`
  держит воркер часами. `"Infinity"` даёт необработанный `OverflowError` (ловятся только
  `InvalidOperation, ValueError`), и снятие магазина падает целиком. `"-100"` принимается как цена.
- `backend/app/shop/connectors/admitad_sela.py:95` `_FOOTNOTE_RE = r"\s*\*\s*…"` через `re.sub` по
  необрезанному `<description>` (обрезка `MAX_DESCRIPTION` идёт ПОСЛЕ, в `clean_description`). Замер: 20k
  пробелов 2,5 с, 40k пробелов 4,8 с, растёт сверхлинейно.
Правка:
```python
_MONEY_RE = re.compile(r"\d{1,9}(?:\.\d{1,4})?")
if not _MONEY_RE.fullmatch(cleaned): return None   # до Decimal; цена > 0 проверять отдельно
```
в SELA обрезать ДО регэкспа (`text = text[:MAX_DESCRIPTION * 2]`) и убрать ведущий `\s*` из шаблона (пробелы
всё равно чистит `clean_description`). Нормализацию снятия лучше увезти в `asyncio.to_thread`.

**M-3. SVG-логотип сети: чтение локальных файлов и бомба по памяти (resvg).**
`backend/app/services/shop_logo.py:64-77`. `resvg_py.svg_to_bytes` резолвит `<image href="/abs/path.png">` с
диска. Воспроизведено: SVG с `href` на локальный PNG отрисован (пиксель `(255,0,0,255)`). Результат уходит в
ПУБЛИЧНЫЙ `shop/stores/…`, то есть любой картинко-файл из контейнера медиа-воркера можно вывести в шапку
магазина. Растр строится с `width=1600` и высотой по пропорции viewBox: `viewBox="0 0 1 60"` дал 1600×96000
(около 614 МБ RGBA) ещё ДО пиксельного гарда Pillow. Растяжка сильнее кладёт воркер по OOM.
Источник: поле `image` кампании Admitad (грузит рекламодатель), то есть полудоверенный.
Правка: до resvg отбрасывать SVG с `<image`/внешним `href` (кроме `data:`) и с соотношением сторон viewBox
больше 20:1; либо считать высоту самим и подавать `height=min(h, 2000)`.

**M-4. Название СВОЕЙ вещи из гардероба уходит в fashn.**
`backend/app/workers/wardrobe.py:110`: `GarmentHint(title=item.title, …)` строится для ВСЕХ источников, не
только `SHOP_PRODUCT`. У своих вещей `title` задаёт сам пользователь (`SetTitleIn`, свободный текст до 120
символов). Комментарий рядом утверждает «Название и категория товара, ничего о человеке», для OWN это неверно.
Трансграничная Цель 7 в `pd-consent.md` описывает передачу фотографии, а не текста пользователя. Заодно это
канал промпт-инъекции в платный генератор (результат виден только автору, квота есть).
Правка:
```python
garment = GarmentHint(title=item.title if from_shop else None, category_key=item.category_key)
```
(или явное решение владельца и строка в согласии, D-05 legal за ним).

### LOW

**L-1. SSRF-гард пропускает не-глобальные диапазоны.** `backend/app/services/shop_media.py:123-131`:
`100.100.100.200` (CGNAT 100.64/10, у ряда облаков там метаданные) → `url_allowed` = True. Правка:
`return not ip.is_global or ip.is_multicast`. TOCTOU DNS-rebinding между `getaddrinfo` и connect остаётся
(принятый риск, как в `tryon.py`).

**L-2. Необработанный `src` кадра не проверяется на схему, и не-http строка презайнится из приватного бакета.**
`backend/app/services/shop_service.py:698-711` → `storage.url()` (`storage.py:213-217`): если `<picture>` в фиде
это не `http…`, а, скажем, `wardrobe/<hex>.jpg`, API отдаст presigned GET на приватный объект. Ключи там
`uuid4().hex`, угадать нельзя, отсюда LOW. Правка: в `gallery()`/`_apply_one` оставлять только `http(s)` URL,
в `_picture_meta` пропускать не-http `src`.

**L-3. Гонка submit партий кадров, бюджет может уйти примерно вдвое.** `backend/app/services/shop_frames.py:1149`:
проверка `_in_flight` без лока, а строка `ShopFrameBatch` пишется только после скачивания всех кадров (минуты).
Submit ставится с РАЗНЫМИ `_job_id` (после каждого коннектора, почасовой, после партии,
`workers/shop.py:449,573,601`), медиа-воркер по умолчанию исполняет до 10 задач сразу. Два submit выбирают
одних и тех же кандидатов (`order_by(id)`) и платят дважды. Пользователь запустить разбор не может, потолок
100 позиций на партию, в деньгах это единицы долларов. Правка: `pg_advisory_lock` на время submit или один
фиксированный `_job_id="shop_frames_submit"`. Там же оценка токенов считает кадр 512×768; реальный кадр до
512×1568 обходится примерно вдвое дороже, для бюджета это стоит учесть.

**L-4. `results_url` из ответа API получает `x-api-key`.** `backend/app/services/shop_frames.py:931-934`: URL не
сверяется с `shop_frames_endpoint`, `foreign_client` по умолчанию `follow_redirects=True`, а httpx при
редиректе на другой origin снимает только `Authorization`, но не `x-api-key`. Правка: проверять
`results_url.startswith(self._endpoint + "/")` и передавать `follow_redirects=False`.

**L-5. Ссылка на фид Admitad: секрет в логе и http.** `backend/app/shop/networks/admitad.py:141-154`,
`base.py:43`. `products_xml_link` у Admitad обычно содержит `?user=…&code=…` (доступ к выгрузке фида; вид
ссылки в репо не зафиксирован, НУЖНО СВЕРИТЬ на живом ответе). httpx на INFO пишет URL целиком, а
`_MaskQuerySecrets` маскирует только `_gs_at|api_token`. Строка попадает в Loki, а оттуда в `/admin/logs/dump`.
Если ссылка `http://`, фид качается открытым текстом и MITM может подменить `out_url` (фишинг в openURL).
Правка: добавить `code` в `_QUERY_SECRET_RE`; `xml_link = "https://" + xml_link[7:]`, если он `http://`.

**L-6. GdeSlon читает страницу целиком до потолка.** `backend/app/shop/networks/gdeslon.py:141-156`: `resp.content`
(с распаковкой gzip) целиком в памяти, `MAX_FEED_BYTES` проверяется после. Коннектор выключен (D-0.44). Правка:
`stream()` + счётчик, как у Admitad.

**L-7. Промпт-инъекция через название/магазин из фида (Sonnet, fashn).** `shop_frames.py:370,515`,
`packshot.py describe_garment`. Ограничено: forced tool, `parse_result`/`parse_box` отвергают NaN/inf/выход за
0..100/не-перестановку (проверено по коду), кроп ≥ 16 px. Магазин может испортить только свою карточку.
Информационно.

## Что проверено и в порядке (PASS)

- XML: `XMLPullParser` на expat 2.7.3 (в образе Debian expat ≥ 2.5). Billion laughs отбит («amplification
  factor breached», 0,06 с), внешняя сущность `SYSTEM "file:///etc/passwd"` даёт `undefined entity`, файл не
  читается. Потолок 256 МБ считается по распакованным байтам (`aiter_bytes`).
- Секреты сетей: `backend/.env.admitad`, `.env.gdeslon` под `.env.*` в `.gitignore`, в `git ls-files` их нет.
  Значения (сверка по байтам, без печати) не найдены ни в истории `98ed8a2..HEAD`, ни в `app/tests/scripts/docs`.
  Фикстуры `tests/fixtures/shop/*.xml` обезличены (`*.example`, без телефонов и почт). Admitad-секрет уходит
  только в Basic-заголовок, `NetworkError` без query и без `from exc`.
- Партнёрская ссылка: subid = `sha256(access_token)[:16]`, user_id не пишется; `http(s)` проверяется при
  снятии (`bad_out_url_scheme`), при выдаче (`shop_service.py:1409`) и на клиенте
  (`ShopProductScreen.tsx:196`). Open redirect нет: URL отдаётся в JSON, не через 30x.
- Медиа в воркере: хук на каждый запрос, включая редиректы; только `image/*`; потолки по Content-Length и по
  телу; `MAX_IMAGE_PIXELS=50M` + явный гард; WebP на входе, на выход идёт наш JPEG/PNG без EXIF; кроп
  зажат в границах кадра.
- Публичный префикс `shop/`: только кадры каталога и полосы, ПД нет. Уборка сирот ограничена `shop/{int}/`,
  логотипы и шкафы не задевает.
- Трансграничка разбора кадров: в Anthropic уходят каталожные кадры, название, категория и магазин. ПД
  пользователя нет, ключей S3 нет (кадры base64, не URL).
- packshot: `follow_redirects=False` + гард на `output_url` без изменений.

## Вердикт

0 CRITICAL, 0 HIGH → **security approve** по линии A.
M-1…M-4 закрыть до выката (правки короткие: M-1 и M-4 по одной строке, M-2 и M-3 по нескольку строк),
LOW в бэклог. M-4 касается и 152-ФЗ: если владелец решит оставить название своих вещей в промпте, нужна строка
в согласии (legal за ним, D-05).

---

## Перепроверка правок 24.09

Skill: `engineering-skills:senior-security`. Смотрел незакоммиченный `git diff HEAD` ветки `shop-feed` и
миграцию `a5df84339801`. Код не трогал. Точечные тесты на `swap_test_c` прошли (logo, connectors, intents_d60,
shop_wardrobe, admin_shop, shop_api, feed_signals, retention): 277 passed. mypy по затронутым модулям чистый.
Цепочка миграций линейная, head `a5df84339801`. Саму миграцию на базе не гонял.

| Находка | Статус | Коротко |
|---|---|---|
| M-1 SSRF через редирект | **закрыта** | общий `shop_media.guarded_client` + `guard_request` на каждом переходе |
| M-2 CPU-DoS цены и регэкспа | **закрыта** | `_MONEY_RE` до `Decimal`, `OverflowError` ловится, сноска без ведущего `\s*` и с обрезкой |
| M-3 SVG: чтение файлов и бомба по памяти | **закрыта частично** | чтение файлов закрыто; бомба по памяти обходится единицами `em`/`%` |
| M-4 | не проверялась | владелец пропустил осознанно |

**M-1, закрыта.** `wardrobe_service._shop_frame_bytes` и все три воркера (`shop_store_logo`, `shop_media`,
`shop_frames_submit`) теперь используют `shop_media.guarded_client`: `follow_redirects=True` и хук
`guard_request` → `url_allowed_resolved` на каждый запрос. Тест `test_unprocessed_frame_redirect_to_internal_host_is_refused`
(302 → `127.0.0.1:18777`) зелёный. Старый путь URL-фото в `add_feed_item` тоже переведён на guarded-клиент и на
`download_image` с потолком `max_photo_bytes` и проверкой `image/*`. Раньше там был голый клиент без потолка
байт, так что это заодно закрывает дыру того же класса.
Что ещё ищет `follow_redirects=True` по всему `app/`:
- `shop/networks/base.py:166` (`NetworkHttp`): YML по `products_xml_link` из API Admitad под OAuth. URL пишет
  сеть, а не магазин и не пользователь, тело разбирается как XML и никуда не отдаётся. Это прежнее решение о
  доверии (строка DFD «Фид сети»). **LOW**: сделать `event_hooks={"request": [shop_media.guard_request]}` и там.
- `ops_service._http_ok`: `health_landing_url`/`health_admin_url` из env. Доверенный вход, находкой не считаю.
- `egress.foreign_client` (по умолчанию `True`): только фиксированные хосты провайдеров. Там, где URL приходит
  из ответа (`packshot`, `tryon`), стоит `follow_redirects=False`.
Непроверенных клиентов на пользовательских или фидовых URL больше нет. Остаётся TOCTOU при DNS-rebinding между
резолвом в гарде и connect в httpx. Он известен (L-1 и докстринг `tryon.py`), правки его не меняли.

**M-2, закрыта.** Замер на ветке: `parse_money` для `"1e9999999"`, `Infinity`, `NaN`, `-100`, `0` и 64-значной
строки возвращает `None` за время меньше 1 мс; `"1 499,00"` → 1499. `strip_footnote` на 200k пробелов, 200k
звёздочек и чередовании «звёздочка + 1000 пробелов» ×200 укладывается в 0,2 мс. Вход режется до
`MAX_DESCRIPTION*4`, шаблон начинается с литерала `\*`, `\s*` упирается в следующую звёздочку, так что время
линейное. Замечание без severity: `\d` в str-регэкспе пропускает юникодные цифры (`"１２３"` → 123). Число всё
равно ограничено 9 знаками, вреда нет. `asyncio.to_thread` для нормализации не сделан. После двух правок
выше это уже не находка, а пожелание.

**M-3, закрыта частично.** Что проверил (скрипт в scratchpad, `svg_raster_width` + настоящий `resvg_py` 0.5.0):
- `href` с абсолютным путём, `&#x2F;`-кодированием (expat раскрывает entity до проверки), пробелами в начале,
  `HREF`, `xlink:href`, `<feImage>`, `<use href=файл#x>`, `xi:include`, `url()` в `<style>` в любом регистре и с
  пробелами, `@import` в CDATA: **всё отклонено**.
- Прошли гард, но файл не прочитан (центр растра не красный): вложенный `data:image/svg+xml` с `<image href=файл>`
  внутри (resvg файл из вложенного SVG не подгружает), `<?xml-stylesheet?>`, CSS-escape `u\72l(`, `url()` в
  хвосте дочернего узла `<style>`. CSS умеет только красить `fill`, а до файловой картинки из CSS не добраться.
  **Утечка локальных файлов закрыта.**
- **Бомба по памяти не закрыта.** `_svg_length` понимает только `px/pt/pc/mm/cm/in`. На `width="1em"` или
  `width="1%"` гард получает `None` и берёт пропорцию из viewBox (`0 0 1 1` → 1:1, ширина 1600), а resvg меряет
  по `width`/`height`. Замер через `shop_logo.rasterize`:
  `<svg width="1em" height="2000" viewBox="0 0 1 1">` → 4,5 с, maxRSS 2,1 ГБ;
  `height="8000"` → 19 с, 3,3 ГБ. На `height="200000"` пробный рендер даже при ширине 200 дал растр 500 млн
  пикселей, при 1600 это десятки ГБ. Rust в resvg при нехватке памяти не бросает исключение, а роняет процесс,
  то есть воркер медиа падает целиком. Вход тот же, полудоверенное поле `image` кампании Admitad, поэтому
  **MEDIUM остаётся**.
  Правка в одну строку, проверена: resvg вписывает картинку в рамку, если заданы обе стороны
  (`width=1600,height=1600` на той же бомбе дал `(1, 1600)` за 0,01 с):
  ```python
  png = resvg_py.svg_to_bytes(svg_string=text, width=width, height=SVG_RASTER_WIDTH, skip_system_fonts=True)
  ```
  Вдобавок в `_svg_aspect` стоит отклонять `width`/`height`, которые есть, но не разобрались (`em/ex/%`), вместо
  тихого отката на viewBox.

**Новых проблем правки не внесли.** Гард SVG отклоняет DOCTYPE-сущности до `ET.fromstring`, а корнем требует
`svg`. `download_image` в `add_feed_item` теперь требует `image/*`, но http-фото из ленты живут только на деве.

### Вердикт перепроверки (линия A)

0 CRITICAL, 0 HIGH → **security approve** для выката бэка. M-1 и M-2 закрыты. M-3 закрыт частично: чтение
файлов закрыто, бомба по памяти через `em`/`%` открыта, MEDIUM. Строку `height=SVG_RASTER_WIDTH` настоятельно
советую влить до выката, иначе одна строка в логотипе сети роняет воркер медиа. LOW: гард на `NetworkHttp`.

## Закрытие остатка M-3 (24.09, после перепроверки)

`shop_logo.py`: в `resvg_py.svg_to_bytes` передаётся и `height=SVG_RASTER_WIDTH`. resvg вписывает
картинку в квадрат 1600×1600 с сохранением пропорций: бомба `width="1em" height="8000"` даёт
4×1600 за 0,02 с, обычный логотип 6:1 (в том числе с `width="100%"`) — 1600×267, как раньше.
Отказ на «неразобранные» `width`/`height` не введён: у реальных логотипов часто `100%`, а рамка
по обеим сторонам уже снимает риск. Статус M-3: **закрыта**.
