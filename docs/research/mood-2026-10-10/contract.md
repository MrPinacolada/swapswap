# Контракт «Твой мудборд» для трёх линий (10.10)

Источник правды для бэкенда, лендинга и CRM. Меняется только через меня (оркестратора); линия,
которой нужно отступить, пишет это в отчёте. Спека: `README.md` рядом; тексты вопросов:
`runbook-v2.2.md` (разделы 3, 4.1–4.4), описания растений: `runbook-v2.md` (строки «Растения:»).

## Шаги (`step` = максимум достигнутого)

1 заявка · 2 направления · 3 фото и рост · 4 драпинг · 5 животные · 6 растения · 7 вопросы ·
8 среда. Отправка — отдельная ручка, статус `SUBMITTED`.

## Ответы (`answers`, каждый раздел пишется целиком)

```jsonc
{
  "directions": [ { "n": 1, "mark": "love|meh|no", "chips": ["серый", "графит"], "text": "" } ],
  "draping":    { "q1": "silver|gold|unknown", "q2": "fresh|dull|unknown",
                  "q3": "fits|tired|unknown",  "q4": "lively|kills|unknown" },
  "animals":    { "me":   [ { "slug": "lisa", "type": "abyssinian|…|текст|null" } ],   // ≤ 2
                  "wish": [ { "slug": "lev",  "type": null } ],                          // ≤ 2
                  "own": "текст ≤ 60 | null",
                  "features": ["lines", "gaze"],          // ≤ 3
                  "feature_other": "текст ≤ 100 | null",
                  "text": "текст ≤ 300" },
  "plants":     [ { "slug": "anemone", "mark": "love|meh|no", "chips": [], "text": "",
                    "aspiration": "me|wish|null" } ],     // aspiration только при love
  "questions":  { "1": ["а", "в"], "2": ["д"], "3": ["а"], "4": ["г"], "5": ["б"], "6": ["г"],
                  "7": [] },                              // 4, 5, 6 ровно одна буква; 1, 2, 3 ≥ 1; 7 ≥ 0
  "env":        { "spaces": [ { "space": "forest", "variety": "coniferous|own",
                                "own": "текст ≤ 60 | null" } ],              // 1–2
                  "atmosphere": "soft_sunny|cool_foggy|dark_mysterious|bright_dynamic|quiet_contemplative" }
}
```

- Буквы вопросов кириллицей `а б в г д` (как в `bridge.POLE_OF`).
- `chips` — куски описания направления или растения, разбитые по «,» и «;» (≤ 20 штук, каждый
  ≤ 60 символов); `text` ≤ 300. После `love` и `meh` нужен хотя бы один чип или 3 символа текста.
- Рост отдельно: `height_cm` 140–200.

## Слаги

- Направления: `n` 1–14 = номер паспорта владельца = порядок показа (с 14.10, спека §3в; до этого
  — ранбук 4.1). Названия в `moodboard_vocab.DIRECTIONS`.
- Животные (`slug` → имя в `bridge.ANKETA_ANIMALS`): `koshka` кошка, `lisa` лиса, `rys` рысь,
  `kosulya` косуля, `loshad` лошадь, `voron` ворон, `sokol` сокол, `pantera` пантера,
  `lebed` лебедь, `vydra` выдра, `lev` лев, `delfin` дельфин.
- Типы кошки: `abyssinian` стройная и гладкая (абиссинский тип), `somali` стройная и пушистая
  (сомалийский), `british` округлая и плотная (британский), `oriental` вытянутая и графичная
  (ориентальный), `mainecoon` крупная и фактурная (мейн-кун), `mixed` смешанный тип; «другая
  порода / мой тип» — свободный текст в `type`.
- Признаки животного: `lines` линии тела и головы, `proportions` пропорции и масштаб, `gaze`
  взгляд, `pose` поза и манера держаться, `motion` плавность / резкость движения, `surface`
  шерсть, перья, поверхность, `silhouette` силуэт в пространстве, `other` другое.
- Растения (`slug` → `bridge.ANKETA_PLANTS`): `anemone` анемон, `poppy` мак, `iris` ирис,
  `camellia` камелия, `ranunculus` ранункулюс, `magnolia` магнолия, `protea` протея,
  `dahlia` георгин, `clematis` клематис, `hellebore` тёмный морозник.
- Пространства и разновидности (`space/variety` → ключ `bridge.VOTES['env']` по-русски):
  - `forest` лес: `coniferous` хвойный, `deciduous` лиственный, `tropical` тропический,
    `mixed` смешанный;
  - `water` вода: `lake` озеро, `river` река, `sea` море, `ocean` океан;
  - `mountains` горы: `rocky` скалистые, `forested` лесистые, `snowy` снежные,
    `volcanic` вулканические;
  - `open` простор: `meadow` луг, `steppe` степь, `savanna` саванна, `desert` пустыня;
  - `city` город: `modern` современный, `historic` исторический, `gothic` готический,
    `industrial` индустриальный, `lowrise` малоэтажный;
  - `home` дом: `modern` современный, `classic` классический, `country` загородный,
    `eclectic` эклектичный;
  - у любого пространства `own` — «своё» с текстом.
- Атмосферы: `soft_sunny` мягкая и солнечная, `cool_foggy` прохладная и туманная,
  `dark_mysterious` тёмная и загадочная, `bright_dynamic` яркая и динамичная,
  `quiet_contemplative` тихая и созерцательная.
- Фото `kind`: `front`, `profile`, `full` (обязательные), `fav1`, `fav2`.

## Публичные ручки (кука `swap_mb`, заголовок `X-Moodboard: 1` на всех)

Все под `MOODBOARD_ENABLED` (выкл — 404 `not_found`), ошибки в общем конверте
`{error, message, status_code, details?}`. Клиент: `fetch(…, {credentials: 'include'})`.

| Ручка | Тело | Ответ |
|---|---|---|
| `GET /moodboard/status` | — | `{enabled: bool}` (страница решает, показывать ли «Набор закрыт») |
| `POST /moodboard/application` | `{telegram, email, name, consent: true, captcha_token: str\|null, captcha_unavailable: bool, hp_website: str, form_open_ms: int, ym_client_id?, utm_source?, utm_medium?, utm_campaign?, utm_content?, utm_term?, click_id?, click_id_kind?}` | 201 `Draft` + `Set-Cookie` |
| `GET /moodboard/application` | — | 200 `Draft`; нет куки / не найдено / отправлено — 404 `moodboard_not_found` |
| `PATCH /moodboard/application` | `{answers?: {<раздел>: <значение>}, height_cm?: int, step?: int, events?: [{kind: "enter"\|"done", screen: str ≤ 40, at: ISO}]}` (≤ 200 событий за раз) | 200 `Draft`; невалидный раздел — 422 `validation_error` |
| `POST /moodboard/application/photos` | multipart `kind`, `file` | 200 `Draft`; не JPEG/PNG или исходник > 2048 по длинной стороне — 422 `invalid_image`; > 8 МБ (тело > 10 МБ) — 413 `file_too_large`; вторая загрузка, пока идёт первая, — 429 `rate_limit_exceeded` |
| `DELETE /moodboard/application/photos/{kind}` | — | 200 `Draft` |
| `POST /moodboard/application/submit` | `{captcha_token: str\|null, captcha_unavailable: bool}` | 200 `{status: "SUBMITTED"}` + кука гаснет; не хватает — 422 `moodboard_incomplete` с `details.missing: ["photos.front", "directions", …]` |

`Draft` = `{step, status: "DRAFT", height_cm: int|null, answers, photos: [{kind, w, h}],
metaphor_order: {animals: [slug ×12], plants: [slug ×10]}}`. `metaphor_order` бэк задаёт на
создании: перемешивание детерминированно по `id` заявки (`random.Random(id).shuffle`, как
`bridge.shuffled`).

## CRM-ручки (`ModeratorUser`; ник, почта, имя и фото — только супер-админу)

| Ручка | Ответ |
|---|---|
| `GET /admin/moodboard/applications?status=&page=&limit=` | `{items: [{id, name, telegram, email, status, step, minutes, active_minutes, created_at, submitted_at, duplicate_of, captcha_unavailable, captcha_unavailable_submit, anonymized}], total}` |
| `GET /admin/moodboard/applications/{id}` | то же + `height_cm, answers, metaphor_order, photos: [{kind, w, h, url}], funnel: [{screen, seconds}], consent_at, consent_version` |
| `GET /admin/moodboard/applications/{id}/export` | JSON-файл `{id, height_cm, answers, metaphor_order, bridge_names: {animals, plants, env, atmosphere}, minutes}` |

- Модератору `name`, `telegram`, `email` = `null`, `photos[].url` = `null`.
- `url` — presigned на 10 минут; каждый ответ карточки с фото супер-админу пишет в журнал CRM
  `MOODBOARD_PHOTO_VIEW`.
- `duplicate_of` — `id` самой ранней другой заявки с тем же ником или почтой, иначе `null`.
- `minutes` — от первого до последнего события, целые; `null`, если событий нет.
- `active_minutes` (список и карточка) — сумма `funnel[].seconds` по экранам в минутах, округлённо; `null`, если событий нет.
- `bridge_names.atmosphere` — русское имя атмосферы из `bridge.ENV_ATMOSPHERES` или `null`.
- Анонимизированная заявка (`anonymized: true`): контакты `null`, фото без `url`.

## Дополнение 10.10 (вопросы CRM-линии)

- **Имена экранов в `events[].screen`** (лендинг шлёт ровно такие): `intro`, `apply`,
  `dir-1` … `dir-14`, `photos`, `drape-1` … `drape-4`, `animals-grid`, `animal-<slug>`
  (уточнение), `animals-why`, `plant-<slug>`, `plant-<slug>-asp` (вопрос «это ты или хотела бы»),
  `q-1` … `q-7`, `env-space`, `env-<space>` (разновидность), `env-atmo`, `submit`.
- **`funnel[].seconds`**: по каждому экрану сумма секунд от `enter` до следующего `done` этого же
  экрана по всем заходам (повторы складываются; `enter` без пары секунд не добавляет, но экран с
  `enter` и без единого `done` даёт строку с 0 секунд). Порядок строк — по первому `enter`.
- **Обезличенная заявка**: `photos` остаётся списком слотов `{kind, w, h}` с `url: null`;
  CRM показывает «удалено».
- **`limit`**: 1–100, по умолчанию 30.
- **CRM-ручки работают всегда**, независимо от `MOODBOARD_ENABLED` (флаг закрывает только
  публичные `/moodboard/*`): выключенный набор не должен прятать уже собранные анкеты.
- **Env**: только `MOODBOARD_ENABLED` и `MOODBOARD_COOKIE_SECURE`; сроки, версия согласия и
  лимиты — константы в коде (владелец 10.10).
- **Правки после второй проверки (10.10).** Параллельная загрузка фото на ту же анкету — 429
  `moodboard_upload_busy` (лендинг тихо повторяет только его); часовой лимит фото — обычный 429
  `rate_limit_exceeded`. Узкие окна создания заявки — по адресу (IPv4) или /64 (IPv6), сверху
  120 в сутки на /24 (/64): CGNAT мобильных операторов не упирается. События принимаются в окне
  «срок черновика плюс сутки назад, сутки вперёд».
