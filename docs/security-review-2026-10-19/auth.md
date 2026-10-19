# HARD RULE #5 — еженедельный security-прогон, линия «auth и доступ» (2026-10-19)

Skill: `engineering-skills:senior-security` (STRIDE по границам доверия, OWASP A01/A04/A07/A09,
матрица severity «impact × exploitability»).

Объём: весь код `main` на `0de79ea`, с упором на дифф `601fafd..main` (`backend`, `mobile`,
`frontend-admin`). Участки: телефон+код (`api/auth.py`, `services/sms_service.py`,
`services/tg_code_service.py`, демо-логин), JWT access/refresh + `token_version`
(`core/security.py`, `api/deps.py`, посевной токен, `ModeratorUser`/`SuperAdminUser`), WS-рукопожатие
(`api/ws.py`, `ws/manager.py`), рейт-лимиты auth (`core/ratelimit.py`), учётки/инвайты/passkey CRM
(`api/admin.py`, `api/admin_accounts.py`, `services/admin_account_service.py`,
`services/passkey_service.py`), IDOR на всех пользовательских роутерах, гарды и аудит всех `/admin/*`.

Метод: каждый кандидат прочитан по пути роут → зависимость → сервис → запрос. Репозиторий не
менялся, pytest не запускался, внешних/платных вызовов не было, `.env` не читались. Одна находка
(H-1) воспроизведена локальным скриптом на фейковом Valkey
(`scratchpad/hr5/otp_race_sim.py`, без сети). Три IDOR-линии шли параллельно, их кандидаты
перепроверены вручную; что не подтвердилось по коду — в отчёт не попало.

Предыдущие отчёты прочитаны: `docs/security-review-2026-08-19.md`,
`docs/security-review-2026-09-24-shop-feed-{A,B}.md`, `docs/security-review-2026-09-24-promo-codes.md`.
Принятые там риски (промо L-1/L-3/L-4/L-5, D-60 остаточные каналы, TOCTOU общего `enforce` в
TECHDEBT) не переоткрываются; переносы помечены «перенос».

## Сводка

| Severity | Кол-во | Что |
|---|---|---|
| CRITICAL | 0 | — |
| HIGH | 1 | H-1 гонка на `/auth/verify`: кап попыток не ограничивает число сравнений кода |
| MEDIUM | 6 | M-1 повтор устаревшего refresh гасит живую семью; M-2 бесплатная примерка образа; M-3 resolve споров без аудита; M-4 PATCH notify-targets в обход S-гарда; M-5 блок-лист раскрывает скрытые профили и операторов; M-6 (перенос 08-19) профильные чтения без лимита |
| LOW | 19 | см. раздел LOW |
| INFO | 6 | см. раздел INFO |

Вердикт линии: **security revise** (1 HIGH). Деньги/журнал баллов по-прежнему держат инварианты
(см. «Проверено»); H-1 закрывается правкой в один метод плюс окно на ручке.

---

## Findings

### HIGH

**H-1. `/auth/verify`: кап «5 попыток» не ограничивает число сравнений — параллельная пачка перебирает 4-значный код за один запрос кода.**
`backend/app/services/sms_service.py:349-375` (`verify_code`), `backend/app/api/auth.py:106-111`
(на ручке нет ни одного окна), `backend/app/core/config.py:107-110,117` (код 4 цифры, 5 попыток,
3 кода/сутки, локаут 30 мин).

- STRIDE: Spoofing на границе «телефон → сессия», A07:2021 (Identification and Authentication
  Failures), класс TOCTOU — тот же, что закрыли для промокодов 24.09 (M-1), но здесь энтропия
  10^4, а не 2^59.
- Порядок в `verify_code`: `EXISTS lock` (353) → `GET code` (357) → `compare_digest` (361) → только
  потом `INCR att` (363) и локаут на пятой (365-367). Сравнение стоит ДО учёта попытки, обе
  проверки перед ним — чтения. N параллельных запросов проходят `GET code` раньше, чем пятая
  неудача успеет поставить лок и удалить код, и все N сравниваются с живым кодом.
- Воспроизведено локально (`otp_race_sim.py`, фейковый Valkey, уступающий loop на каждой
  команде как сетевой roundtrip): верный код, поставленный в пачку ПОСЛЕДНИМ, проходит при 20, 200
  и 2000 параллельных попытках; `locked=0` во всех трёх прогонах.
- Сценарий: атакующий знает номер жертвы → `POST /auth/request-code` (жертве приходит звонок, код
  живёт 10 мин) → синхронизированная пачка `POST /auth/verify` (HTTP/2 single-packet или
  last-byte sync, несколько сотен–тысяч запросов) с разными кодами. Вероятность за один код
  ≈ N/10 000; три кода в сутки, ограничений по IP на `verify` нет. Итог — токены жертвы без
  знания кода, в худшем случае за неделю против любого номера. Демо-аккаунт App Review с
  фиксированным кодом (sms_service.py:267-274) берётся тем же способом сразу.
- Почему HIGH, а не CRITICAL: нужен race-инструментарий и окно 10 минут, жертва видит звонки.
  Почему не MEDIUM: это прямой обход единственного фактора аутентификации.
- Правка (две точки):
  ```python
  # services/sms_service.py: verify_code — попытка учитывается ДО сравнения, атомарно (INCR)
  att_key = self._k("att", phone)
  attempts = await self._redis.incr(att_key)
  await self._redis.expire(att_key, s.sms_code_ttl_sec)
  if attempts > s.sms_max_verify_attempts:
      await self._redis.set(lock_key, "1", ex=s.sms_lockout_sec)
      await self._redis.delete(self._k("code", phone), att_key, self._k("pending", phone))
      raise SmsRateLimited("Слишком много попыток. Попробуй позже.", s.sms_lockout_sec)
  if not hmac.compare_digest(str(stored), code):
      if attempts >= s.sms_max_verify_attempts:  # пятая мимо → лок и сжечь код, как сейчас
          ...
      raise SmsCodeInvalid()
  ```
  ```python
  # api/auth.py: verify — окна на ручке, через АТОМАРНЫЙ enforce_fixed (ratelimit.py:157), не enforce
  await enforce_fixed(redis, [Window(f"rl:verify:ip:{ip}", 30, 300),
                              Window(f"rl:verify:phone:{hashlib.sha256(body.phone.encode()).hexdigest()[:16]}", 10, 600)])
  ```
  Тест на зубы: 50 параллельных неверных + верный последним → ни одного 200, не больше 5
  сравнений (считать через мок), лок стоит. Без правки тест обязан падать.

### MEDIUM

**M-1. Повтор refresh-токена из УСТАРЕВШЕЙ семьи гасит живую семью — постоянный принудительный logout по одному украденному когда-то токену.**
`backend/app/services/auth_service.py:136-150` (`rotate_refresh`).

- Порядок: `SET NX rt:spent:{jti}` (138) → если не взялся — `bump_token_version` (140) и 401
  `token_reuse` → и только потом сверка `claims.token_version != user.token_version` (149).
  Токен с `tv`, уже отозванным бампом (например, после прежней кражи или отключения), при первом
  предъявлении берёт jti и получает 401 по версии, при втором — «повтор» и новый бамп, который
  убивает ТЕКУЩУЮ семью жертвы. Повторять можно весь срок жизни refresh (30 дней,
  `config.py:79`), `/auth/refresh` ограничен только 30/5 мин на IP (auth.py:186-195).
- STRIDE: Denial of Service (целевой), побочно — обесценивание ответа на кражу: «выйти везде»
  становится бесполезным, пока старый токен у атакующего.
- Правка: бампать только живую семью.
  ```python
  if not claimed:
      async with sm() as session:
          current = await session.scalar(select(User.token_version).where(User.id == claims.user_id))
      if current is not None and current == claims.token_version:  # повтор ЖИВОЙ семьи = кража
          await bump_token_version(sm, claims.user_id)
      raise AppError("token_reuse", "Сессия отозвана из соображений безопасности. Войди заново.", 401)
  ```
  `tests/test_refresh.py::test_refresh_reuse_revokes_family` остаётся зелёным; добавить тест
  «повтор токена с tv=0 при user.tv=1 не меняет tv».

**M-2. Примерка образа становится бесплатной, если удалить свою вещь посреди цепочки (деньги: вызовы fashn).**
`backend/app/api/wardrobe.py:1564-1583` (списание квоты/LOOK), `:1611-1626` (план с S3-ключами
вещей), `backend/app/services/wardrobe_service.py:981-986` (`DELETE /wardrobe/items/{id}` сразу
удаляет объекты S3), `backend/app/workers/look_tryon.py:328-332` (`storage.get` упал → `failed_slot`,
цепочка останавливается, вызов не считается), `:417-428` (≥1 успешный шаг → кадр сохраняется,
`if not full and charge: _refund`).

- Сценарий: образ из 4 вещей → `POST /looks/{id}/tryon` → пока идут шаги 1–3 (15–60 с каждый),
  `DELETE /wardrobe/items/{id}` четвёртой → воркер получает частичный результат из 3 оплаченных
  вызовов, сохраняет его пользователю и ВОЗВРАЩАЕТ списание (бесплатный лук или LOOK-кредит).
  Бесплатный лук восстанавливается каждый раз, так что один новый аккаунт крутит это до
  `look_tryon_daily_cap=20` (`config.py:816`, не возвращается) — до ~60 вызовов fashn в сутки
  на аккаунт за ноль кредитов.
- Это не IDOR, а обход платежа через собственное действие; правило «частичный результат
  бесплатен» (§4.1) писалось под отказ провайдера, а не под действие пользователя.
- Правка (воркер): читать ВСЕ кадры вещей до первого вызова провайдера; нет вещи → полный провал
  без единого вызова (возврат честный, стоимость ноль).
  ```python
  garments: list[bytes] = []
  for step in plan:
      try:
          garments.append(await storage.get(str(step["garment_key"])))
      except Exception:
          failed_slot = str(step["slot"]); break
  if len(garments) < len(plan): ...  # done_steps=0 → ветка полного провала (строка 400)
  ```
  Либо не возвращать списание, если `failed_slot` вызван отсутствием кадра при `calls_made > 0`.

**M-3. Разрешение споров двигает баллы, штрафует и банит — без строки аудита и без `moderator_id`.**
`backend/app/api/admin.py:159-186` (`POST /admin/deals/{id}/resolve`), `:187-209`
(`/post-dispute/resolve`), `backend/app/services/deal_service.py:659-712` (`admin_resolve`:
CREDIT/RELEASE, `apply_penalty`, `banned_until`), `:746-800` (`admin_resolve_post_dispute`: DEBIT,
RELEASE, штраф, бан). В `deal_service.py` единственный `audit_service.record` — takedown (`:1499`).

- STRIDE: Repudiation. После D-139 в CRM несколько именных операторов; кто именно отдал вердикт
  (а это чужие баллы и бан на `fraud_ban_days`) не записано нигде, кроме Loki на 30 дней.
  Бан по жалобе (`user_block_service.py:284`) и ручной бан (`admin_user_service.py:344`)
  аудитируются — здесь дыра в том же классе действий, который D-113 обещал покрыть.
- Правка: прокинуть `moderator_id`/`ip` в оба сервиса и писать в ТУ ЖЕ транзакцию:
  ```python
  audit_service.record(session, AdminAuditAction.DEAL_DISPUTE_RESOLVED, moderator_id=moderator_id,
                       moderator_ip=ip, target_type="deal", target_id=deal.id,
                       reason=f"outcome:{outcome}", amount=price)
  ```
  плюс `ADD VALUE IF NOT EXISTS` для двух значений enum.

**M-4. `PATCH /admin/notify-targets/{id}` выключает адресата ops-алертов в обход S-гарда, «последнего включённого» и аудита, стоящих на DELETE.**
`backend/app/api/admin.py:1597-1605` (ModeratorUser, `target.enabled = body.enabled`, без
проверок и аудита) против `:1608-1640` (DELETE: SuperAdminUser + гард «последний включённый» +
`NOTIFY_TARGET_DELETED`).

- Сценарий: приглашённый оператор (или утёкшая сессия оператора) выключает все адресаты → отказ
  алертинга проявляется тишиной — ровно то, против чего ставили гард на DELETE (tester-gate
  08-19, R-42).
- Правка: на `enabled=False` — тот же гард и аудит, зависимость `SuperAdminUser`; включение
  оставить модератору.

**M-5. Блокировка раскрывает имя и аватар скрытых профилей (#41 opt-out) и display name операторов CRM (R-56); перебор id без лимита.**
`backend/app/services/user_block_service.py:55-62` (`_require_target`: только существование,
админ-строки не отсекаются), `:93-100` (`list_blocked` отдаёт `User.name`, `User.avatar_url` без
`public_hidden`/`is_admin_phone`), `backend/app/api/users.py:303-313`, `:316-322` (нет окна;
CurrentUser). Админ-строка хранит display name оператора при `public_hidden=True`
(`admin_account_service.py:358-363`).

- Сценарий: `POST /users/{id}/block` подряд по id → `GET /users/me/blocked` → имена и аватары
  всех, кто спрятал профиль, и имена операторов. Публичный профиль (`users.py:170-181`) и
  `/items` (`:224-232`) это прячут; `report` тем же 404/204 — оракул существования id.
- Правка: в `list_blocked` выбрать ещё `User.public_hidden, User.phone`, в роутере
  `name/avatar = None if hidden or is_admin_phone(phone)`; в `_require_target` админ-строку →
  404; на `block` — `enforce_fixed` 30/мин.

**M-6 (перенос 08-19, остаётся открытым). Чтения профилей и вещей по последовательным id без рейт-лимита.**
`backend/app/api/users.py:162-207` (`/users/{id}/public`), `:210-266` (`/users/{id}/items`),
`backend/app/api/items.py:1022-1037` (`GET /items/{id}`) — все `CurrentUser`, ни одного `enforce`.
После D-111 гео-вектор закрыт (один вектор на владелицу), остаётся выгрузка имён, аватаров,
рейтингов и активных вещей всей базы одним токеном. Правка — `enforce_fixed` 120/мин + 2000/сутки
на viewer.

### LOW

- **L-1.** `GET /items/{id}` отдаёт ACTIVE-вещь блокировавшего/блокированного и чужой
  `owner_id` с кругом: `_may_read_foreign_item` проверяет только «владелец не удалён»
  (`items.py:998-1000`), лента (`:659-661`) и favorites блок учитывают — D-63 обходится перебором
  id. Правка: `and not await user_block_service.pair_blocked(session, viewer_id, item.owner_id)`.
- **L-2.** Избранное отдаёт фото и текст чужой вещи в PENDING/NEEDS_REVIEW (`favorite_service.py:174-236`,
  состояние `paused`): после пересдачи с новыми фото сохранившие видят контент ДО модерации.
- **L-3.** `published_resubmits_left` считается для чужой вещи из ленты и выдаёт REJECTED плюс
  число пересдач (`api/wardrobe.py:227-231`), хотя `_public_status` (`:136-159`) это маскирует.
  Правка: `and wi.source_type == WardrobeSourceType.OWN`.
- **L-4.** `from-feed` (`wardrobe_service.py:572-578`) и `/tryon` (`api/tryon.py:98-100`) не
  проверяют `deleted_at` владельца вещи, в отличие от `GET /items/{id}`; бэклог ACTIVE-вещей
  ушедших (`account_service.py:165-168`) копируется в шкаф.
- **L-5 (перенос 09-24 B-L2, открыт).** `POST /shop/products/{id}/skip` — 204 на HIDDEN/
  невыпущенные (`shop_service.py:2609`), оракул каталога + мусорные `ShopSwipeLeft`.
- **L-6.** Свайп влево по любому id любого статуса/города/своему (`swipe_service.py:34-47`):
  оракул + `left_count` в ранжировании (`feed_ranking.py:123,246`).
- **L-7.** `add_favorite` без проверки блока (`favorite_service.py:93-109`) → заблокированный
  вызывает `item:watched` и пуш блокировавшей (`favorites.py:152-163`).
- **L-8.** Вывоз: дедуп по номеру (`pickup.py:93-110`) стоит ДО капчи (`:118-128`) — при включённой
  капче и плохом токене номер с открытой заявкой получает 201, остальные 422: оракул против
  обещания «одинаковый ответ» (`:17-18`).
- **L-9.** WS принимает JWT и через `?token=` (`api/ws.py:29,41-42`); мобилка шлёт subprotocol
  (`mobile/src/ws/socket.ts:75`), но любой клиент на query кладёт токен в access-лог uvicorn,
  а `_RedactSecrets` маскирует только значения из настроек (`logging_setup.py:53,117`).
  Правка: убрать fallback или маскировать `token=` в `full_path`.
- **L-10.** Демо-логин App Review: фиксированный код (`sms_service.py:267-274`) на том же бюджете
  15 догадок/сутки навсегда; после H-1 это единственная защита аккаунта. Ротация (todo 08-19)
  и длина ≥ 8 — в `_forbid_insecure_prod` гарда на длину нет (`config.py:114-115`).
- **L-11.** `tg.py:59-60` — `compare_digest` на `str`: не-ASCII сегмент пути или заголовка даёт
  `TypeError` → 500; `admin.py:522-526` уже сравнивает байты.
- **L-12.** `/auth/telegram-ticket`: 400 `no_active_code_session` против 200 — оракул «для этого
  номера запрошен код за последние 10 мин» (`tg_code_service.py:101-102`), и любой сжигает чужой
  кап 20 тикетов/сутки (`:110-113`).
- **L-13.** Без аудита: создание/пауза/резюм посевных (`admin.py:1396-1453`, только лог),
  `DELETE /admin/passkeys/{id}` (`:751`, disable аудитируется), `POST/PATCH notify-targets`
  (`:1585-1605`), админ-роутер событий (`events.py:161-316`), статусы feedback/pickup.
- **L-14.** Супер-путь: `_require_passkey_factor` спит при `WEBAUTHN_REQUIRED=false`
  (`deps.py:303-321`, дефолт `config.py:1885`), а первый ключ бампает `tv` только приглашённым
  (`admin.py:692-698`) — pwd-only токен супера, выданный до первого ключа, живёт до 12 ч
  (`config.py:1845`). Значение флага на проде отсюда не видно.
- **L-15 (TECHDEBT, подтверждён).** Общий `enforce` — две фазы без атомарности
  (`ratelimit.py:126-148`); на нём admin login (`admin.py:510,561`), request-code, tg-ticket,
  invite accept. `enforce_fixed` (`:157-186`) уже атомарен — перевести auth-окна на него.
- **L-16.** `POST /referrals/confirm` — `CurrentUser`, не `ActiveUser` (`referrals.py:191`);
  `_decide` проверяет только реферера (`referral_service.py:316-321`). `GET /referrals/resolve/{token}`
  без потолка длины (`schemas/referral.py:42` есть только у claim).
- **L-17.** Обложка события читается целиком до проверки размера (`events.py:70-72`, M only);
  рядом `admin_autopost.py:412` читает с капом.
- **L-18.** `/tryon` возвращает и кредит, и слот дневного капа на ЛЮБОМ исключении
  (`api/tryon.py:311-314`), включая `failed`/таймаут провайдера; если fashn биллит такие задачи,
  один кредит даёт неограниченные оплаченные вызовы. Поведение биллинга fashn по коду не установить.
- **L-19 (осознанный размен, к сведению).** Пер-телефонный кап 3 кода/сутки + локаут — целевой
  login-DoS: три `request-code` и пять неверных кодов закрывают жертве вход на сутки, включая
  TG-фолбэк (без живой сессии тикет не выдаётся).

### INFO

- `POST /push/register` переназначает чужой токен устройства регистрирующему (`push.py:120-128`) —
  нужен сам токен.
- `_link_preauth` доверяет клиентскому `launch_id` (`analytics.py:262,297-310`), дедуп-ключ
  глобален (`:438-440`) — write-only, ПД нет.
- Курсор ленты читает `feed_score` любого id (`items.py:780-782`) — оракул существования.
- `GET /post-looks/{public_id}` отдаёт и неопубликованные посты (`autopost/service.py:2916`);
  id — 10 случайных символов (`:127,141`).
- Любой модератор видит телефоны (`admin.py:981`), телефоны вывоза (`:1266`) и переписки
  (`:830-855`) — по дизайну CRM, только лог.
- Глобальное окно `invites/accept` 30/5 мин (`admin_accounts.py:159-163`) блокируется кем угодно;
  `categories.py:24` и `moodboard.py:260` — нелимитированные чтения БД.

---

## Проверено (держится; file:line)

**JWT и зависимости.** HS256, секрет ≥ 32 в проде, дефолт запрещён (`config.py:2007-2010`);
тип токена проверяется структурно (`security.py:295-300`, `admin_pending` — отдельный тип
`:262-267`); `tv` сверяется на каждом запросе (`deps.py:218-219`), удалённый → 403
(`:212-213`); учётка оператора вне `/admin` → 403 (`:226-227`); посевной токен: запрещённые
префиксы/пути, актуальность jti, пауза, аудит не-GET (`deps.py:85-146`); WS-рукопожатие
зеркалит REST (`ws.py:46-78`: тип, `tv`, бан, удаление, admin-phone, seed), токен в
subprotocol у мобилки (`socket.ts:75`). `/docs` выключены в проде (`main.py:233-243`), CORS по
списку (`:265-271`), TrustedHost при заданном списке (`:262-263`).

**Refresh.** Ротация с атомарным `SET NX` jti (`auth_service.py:136-143`), сверка `tv` (`:149`),
удалённый 403 (`:147`), окно 30/5 мин на IP (`auth.py:186-195`); refresh в SecureStore
`THIS_DEVICE_ONLY`, access в памяти (`mobile/src/store/auth.ts:21-37`), single-flight refresh
и «отозванный второй раз не предъявляем» (`client.ts:54-74,103-160`); токены в логи мобилки
не пишутся (grep `console.*token` пуст).

**SMS-код.** Криптослучайный код (`sms_service.py:271`), `compare_digest` (`:361`), код в Valkey
только ПОСЛЕ ответа шлюза, старый гасится до вызова (`:281-283,341`), развилка
`maybe_delivered` (`:305-340`), кулдаун + суточный кап через `SET NX` (`:251-261`), пер-IP окно
на request-code (`auth.py:64-74`), `dev_code` только при `sms_dev_mode`, прод-гард (`auth.py:101`,
`config.py:2011-2012`), маскировка номера и кода в логе провайдера (`sms_service.py:34-55`),
не-РФ номер отсекается до платного вызова (`:182-185`). Реактивация: `GETDEL` тикета 10 мин
(`auth.py:126-127,165-168`).

**Telegram.** Вебхук: оба секрета обязательны, `compare_digest`, 404 на мисматч (`tg.py:53-62`);
тикет только при живой сессии (`tg_code_service.py:101-102`), кулдаун/кап (`:103-113`),
анти-спуфинг контакта `contact.user_id == from.id` (`:197-205`), `GETDEL` тикета (`:206`),
`compare_digest` номера (`:215`); link-токен одноразов (`tg_bot_service.py:550`), релинк гасит
прежнего владельца chat_id (`:568-574`), `otplink` сжигается `GETDEL` (`:292`); телефон↔chat_id
не попадает в Postgres до верификации.

**CRM.** Общий пароль: байтовый `compare_digest` (`admin.py:524-526`), ≥ 16 символов в проде
(`config.py:2080-2083`), окно на IP (`admin.py:510-519`); именной вход: окна на IP и на логин
(`:561-576`), scrypt n=2^15/r=8/p=3 под семафором в thread pool (`security.py:37-46,150-158`),
dummy-хеш на неизвестный логин — одинаковое время (`:126-132`, `admin_account_service.py:401-435`),
перехеш при росте параметров (`:429-434`). Passkey: челлендж `GETDEL` (`passkey_service.py:86-92`),
RP ID/origins из конфига (`:133-138,195-201`), выключенный ключ отвергается независимо от
`allow_credentials` (`:184-192`), счётчик клонов (`:209-211`), `jti` pending-токена сжигается
(`admin.py:651-655`), `disabled_at` перепроверяется до выдачи (`:624,643`), последний ключ не
удалить/не выключить у приглашённого (`passkey_service.py:252-258`,
`admin_account_service.py:556-571`), первый ключ приглашённого бампает `tv` (`admin.py:692-698`),
disable/reset бампают `tv` (`admin_account_service.py:475,536`). Инвайт: 256 бит, в БД sha256,
атомарный `UPDATE … RETURNING` (`:155-158,262-278`), единый 404 (`:56-59`), re-enroll не
применим к суперу (`:313-314`). `is_moderator` пишется только при accept (`:361`).
Super-only подтверждено: все `/admin/invites|accounts` (`admin_accounts.py`), `billing/adjust`
(`admin.py:1309`), `DELETE seed` (`:1456`), `DELETE notify-target` (`:1608`), `/admin/logs/*`
(`ops.py:102-121`), промокоды и кампании, `PUT /admin/shop/frames`, записи fashion/autopost
шаблонов, `/admin/analytics/events`. `/health/deep`: детали только модератору, 6/60 на IP
(`ops.py:26-54,90-99`).

**IDOR (три линии, подтверждено).** Сделки/чат: все мутации проверяют сторону
(`deal_service.py:205-1291`, `chat_service.py:59-63,87,170`); вещи — владелец
(`item_service.py:189-191`), `WITHDRAWN` → 404 всем (`items.py:1030-1032`); гардероб/образы —
`get_owned_item`/`_owned_look`/`_editable_look` (`wardrobe_service.py:931-944`,
`look_service.py:45-47,78`), чужая вещь в слот образа → 404 (`look_service.py:192-194`,
`shop.py:718-730`); ключей S3 и URL от клиента нет (`tryon.py:217`, `wardrobe.py:1062,1561`);
Shop: `_load_openable`/`_store_live` (`shop_service.py:2038,2132`), курсоры валидируются;
биллинг: вебхук перечитывает платёж из ЮKassa, форма id проверяется (`billing_service.py:837,854`),
spend/revert под advisory-локом (`:190-194,337-388`); промо: атомарный лимитер (`ratelimit.py:1308`);
мудборд: кука `secrets.token_urlsafe(32)` → sha256, HttpOnly/SameSite=Strict/Path
(`moodboard.py:164-175`, `moodboard_service.py:102-120,161-176`), чужие анкеты по id недоступны,
ПД в CRM только суперу (`admin_moodboard.py:39,52`). Mass-assignment нет: `PATCH /users/me` по
полям (`users.py:394-441`), схемы без `user_id/status/role/credits`. Чужие `phone`, согласия,
`token_version`, `banned_until`, точные lat/lon нигде не сериализуются (`users.py:197-207`,
`items.py:131-136`).

**Ошибки/логи.** Единый конверт без трейсбека (`errors.py:86-143`), 422 пишет только
`loc/type` (`:134-142`), секреты вебхуков маскируются и в `uvicorn.access`
(`logging_setup.py:45-50,58-119`).

---

## Статус HIGH из отчёта 2026-08-19

| # | Находка | Статус на HEAD | Где |
|---|---|---|---|
| 1 | Гео-обфускация сжимается триангуляцией (D-111) | **закрыта** | `services/geo.py:142-163`: ключ смещения = только `owner_id`, HMAC на `item_geo_secret`; `items.py:133-136` — единственное место выдачи круга |
| 2 | Фото гардероба переживают удаление аккаунта | **закрыта** | `services/account_service.py:252-318` (ключи шкафа и вырезок удаляются в `delete_account`), `workers/retention.py:631` `purge_deleted_user_wardrobes` + планировщик `:1218` (бэклог) |
| 3 | Загрузки в гардероб и примерка образа без лимита | **закрыта** (кап держится; новая M-2 — обход СПИСАНИЯ, не капа) | `core/ratelimit.py:846` (`wardrobe_upload_quota_exceeded`), `config.py:816` `look_tryon_daily_cap=20` + `ratelimit.py:1052`; `api/wardrobe.py:854` |
| 4 | Откат миграций заклинивает базу | **закрыта решением, не кодом** | D-112 (`docs/DECISIONS.md:3096`): downgrade не поддерживается, путь восстановления — бэкап (`docs/operations/backups.md`). Проверка восстановления — за владельцем |

Прочее из 08-19 в этой линии: «профильные чтения без рейт-лимита» — **открыто** (M-6);
«ротировать `DEMO_LOGIN_CODE`» — из репозитория не проверить (L-10); M-1/M-2/M-4/M-6/M-9 08-19 —
закрыты (подтверждено: `logging_setup.py:45-50`, `billing_service.py:837`, `config.py` гарды,
`pickup.py:98-110`). Из 09-24: B-L2 (skip-оракул) — **открыто** (L-5); A-M4 — пропущено владельцем.

## Что проверить владельцу в Coolify (из репозитория не видно)

`TRUST_PROXY_HEADERS=true` (иначе все пер-IP окна, включая новые для H-1, обнуляются одним
заголовком — `start-api.sh:36` запускает uvicorn с `--forwarded-allow-ips '*'`), `ENVIRONMENT=prod`,
`SMS_DEV_MODE=false`, `DEMO_LOGIN_CODE` ротирован и длиннее 4 цифр, `WEBAUTHN_REQUIRED` (L-14),
`CAPTCHA_ENABLED` (определяет, жив ли L-8), `TRUSTED_HOSTS` не `*`.

## Вердикт

**security revise** по линии «auth и доступ»: 1 HIGH (H-1), 6 MEDIUM. До закрытия H-1 спринт
по этой линии не подписывается. Порядок правок: H-1 (один метод + окно, тест на пачку) →
M-1 (три строки) → M-2 (деньги) → M-3/M-4 (аудит и гард, миграция enum) → M-5/M-6 (маскировка
и окна). LOW — в `docs/TECHDEBT.md`, L-9/L-10/L-11 закрываются по строке каждая.
