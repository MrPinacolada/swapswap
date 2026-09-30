# Telegram-бот — D-65, фаза 1: уведомления

> **Сверено с кодом 2026-09-29.** Построено частично: привязка, согласие, отвязка и модель
> (FR-1/2/3/6/7) сделаны в рамках кассы D-55 PR-B2 — бот сейчас касса + нуджи о нуле баланса +
> код входа (D-73) + служебные сообщения оператору (D-78/D-88). Уведомления о сделках и
> модерации (каталог ниже, FR-4/5, тихие часы, батчи) НЕ построены; эти события уходят пушами
> FCM/APNs (D-129) и по WS. Фаза 2 (платежи) построена раньше фазы 1 — см. [payments.md](payments.md).
> Гейты спеки: PM APPROVE + legal OK-с-условиями + BA APPROVE_WITH_SPEC (2026-07-17).

## Что в коде сейчас иначе, чем здесь

- **Каталог уведомлений не реализован.** Нет `enqueue_telegram_notify` / ARQ-таски
  `send_telegram_notification`, нет точек эмита FR-5, тихих часов, батчей `tg:batch:*`,
  `ConnectionManager.is_online`, флагов `tg_send_timeout_sec` / `tg_notify_moderated_active`.
  Бот пишет сам только о кассе: нуль баланса и зачисление (`backend/app/services/tg_bot_service.py`,
  `notify_no_credits` / `notify_credited`). Судьба фазы 1 после появления пушей D-129 в журнале
  решений не записана.
- **Точки привязки другие** (PM-онбординг не делали): карточка в ленте после каждого 10-го свайпа
  (`mobile/src/components/telegram/TgNudgeCard.tsx`), шторка на 1-м/11-м/21-м… входе в профиль
  (`mobile/src/lib/tgNudge.ts`), строка в профиле. Копия — про пополнение и закончившиеся
  примерки + «+2 примерки», не про сделки.
- **FR-1:** токен `link_<token_urlsafe(24)>` (payload с неймспейсом, а не голый токен), GETDEL в
  Valkey + отдельная транзакция на upsert, без SELECT FOR UPDATE; повторный `/start` тем же
  токеном даёт «Ссылка устарела», а не «Уже подключено». За привязку начисляется `BOT_BONUS`
  (+2, `tryon_bot_bonus_credits`) с анти-фармом `tg_bonus_chats`.
- **Привязка без deep-link.** Вход по коду из Telegram (D-73) сам создаёт `TelegramLink`
  (`tg:otplink:{phone}` → `/auth/verify` → `tg_bot_service.link_after_login`). Согласия Цели 9 при
  этом нет, поэтому бот молчит, пока юзер не включит уведомления в профиле; согласие
  проверяется на каждой отправке (`_chat_or_absence`).
- **FR-3:** `my_chat_member` (kicked) не обрабатывается; заглушки «Я не веду переписку» нет;
  `/start` без payload отвечает текстом OTP-сервиса (при выключенном D-73 бот молчит). Вебхук общий с D-73:
  `backend/app/api/tg.py` отдаёт апдейт сначала `tg_bot_service`, потом `tg_code_service`
  (последний — только при `TELEGRAM_CODE_FALLBACK_ENABLED`).
- **FR-4:** отправка синхронная, через `core/egress.telegram_client` (KZ-туннель по умолчанию,
  `TELEGRAM_VIA_PROXY`); 403 → `BLOCKED` ставится только в путях кассы; 429 `retry_after` и
  backoff не реализованы.
- **FR-7:** удаление аккаунта мягкое (D-33), CASCADE не срабатывает, поэтому с 2026-09-30
  `delete_account` гасит привязку сам (`chat_id` → NULL, `DISABLED`, `telegram_consent = false`),
  бэклог добран миграцией `c7d4a9e1f2b3`, а бот удалённым аккаунтам не отвечает.
- **FR-8:** есть `tg_linked`, `tg_link_expired`, `tg_unlinked {reason: user|stop}`, `bot_linked`,
  `bot_bonus_granted`, `bot_nudge:{outcome}`; нет `tg_link_token_issued`, `tg_notif_*`,
  `tg_deeplink_open`. Тесты — `backend/tests/test_tg_bot.py`.
- **Гэп мобилки жив:** `DealChat` по-прежнему принимает `{ deal: Deal }`
  (`mobile/src/navigation/types.ts`); пуши о сделках поэтому ведут в список сделок
  (`mobile/src/lib/pushRouting.ts`).
- **Нумерация целей в юр-доках другая:** Цель 8 занята кодом входа через Telegram (D-73),
  уведомления/касса бота — **Цель 9**, расчёты — Цель 10 (`backend/app/legal/privacy.md`
  §3.8–3.10). Пункт ToS «привязка ≠ вход» есть (`backend/app/legal/tos.md`). Тексты ниже — черновик
  legal-гейта, в продукте стоят другие формулировки (`mobile/src/lib/telegram.ts`).
- **Конфиг:** бот включён только при всех четырёх `TG_BOT_TOKEN`, `TG_BOT_USERNAME`,
  `TG_WEBHOOK_PATH_SECRET`, `TG_WEBHOOK_HEADER_SECRET`; прод-гард требует оба секрета ≥ 16
  символов. `setWebhook` регистрируется руками, `/health/deep` проверяет его `getWebhookInfo`.

## Зачем

Пушей нет до Sprint 8 (D-10) → все уведомления живут только в in-app WS: «тебя выбрали»
висит непрочитанным, встречи срываются — бьёт по главной метрике (72ч-ликвидность).
Telegram-проникновение ЦА ~90%+. Бот = опциональный канал уведомлений (НЕ вход в аккаунт).

**Практический контекст:** РКН с 10.02.2026 замедляет Telegram (~80% отказов) → бот строго
ДОПОЛНИТЕЛЬНЫЙ канал (in-app WS остаётся основным), отправка с бэка — сразу через
KZ-egress (D-37, `EGRESS_PROXY_URL`). Growth-триггер: ревизия канала при ~50-70k DAU
(ч.8 ст.10 149-ФЗ запрещает иностранные мессенджеры сервисам объявлений от 100k юзеров/сутки).

## Юридическая рамка (legal-гейт, 2026-07-17)

- **Привязка ≠ авторизация (149-ФЗ ч.10 ст.8, штрафы до 700к ₽ с 07.07.2026):** токен только
  из аутентифицированной сессии; НИКАКОГО Telegram Login Widget; бот не создаёт сессий и не
  логинит; UI-копия строго «подключить уведомления», не «войти»; пункт в ToS «привязка не
  является способом идентификации»; отвязка в профиле + /stop.
- **152-ФЗ трансграничка:** отправка бэком в Telegram FZ-LLC (ОАЭ) / Telegram Group Inc. (БВО);
  DPA у Telegram не бывает → отдельное активное согласие в момент подключения (Цель 8, тексты
  ниже), privacy/pd-consent дополняются, РКН-уведомление о трансграничке — ДО первой боевой
  отправки. Риск-акцепт владельца (модель как Gemini/fashn, D-05).
- **Содержимое уведомлений:** без имён/телефонов контрагента, адресов, текстов чата.
  Только факт события + название вещи; детали — по deep-link в приложение.

## Каталог уведомлений (PM-гейт; reminder-рубежи подтверждены PM 2026-07-17)

| Событие | Кому | Текст | Deep-link | Режим |
|---|---|---|---|---|
| deal:accepted | получатель | «Тебя выбрали! Договорись о встрече в приложении» | swap://deal/{id} | сразу |
| deal:requested | отдающая | «Вещь «{title}»: N новых заявок» | swap://item/{id}/requests | батч 5 мин на вещь |
| deal:completed | отдающая | «Готово! За «{title}» начислено +{points} баллов» | swap://deal/{id} | сразу |
| deal:reminder | получатель | 48ч: «Вещь «{title}» ждёт передачи, осталось 24ч» · 71ч: «Осталось около часа! Передай вещь или она вернётся в ленту» | swap://deal/{id} | **только рубежи 48 и 71** (4/24 — in-app only) |
| item:moderated REJECTED | отдающая | «Вещь «{title}» не прошла модерацию: {причина}» | swap://items/mine | сразу |
| item:moderated ACTIVE | отдающая | опционально, за флагом `tg_notify_moderated_active` (default off) | — | — |
| чат-факт | другой участник | «Новое сообщение по «{title}»» (БЕЗ текста и имён) | swap://deal/{id} | батч час, только если получатель офлайн |

НЕ слать: промо/новости в альфе, тексты чата, «вещь всё ещё в ленте», рекомендации.
Тихие часы 23:00–08:00 МСК: отложить до 08:00 (не дропать), >1 за ночь → коалесцировать
в одно утреннее сообщение. Лимит ≤1 уведомление/мин на сделку.

## Онбординг привязки (PM)

Точки: (1) после первой публикации вещи (главная), (2) плашка на «Заявках» при непривязанном
боте, (3) тумблер в профиле. НЕ в онбординге и НЕ обязательный гейт. Отказавшимся — мягкое
напоминание в профиле не чаще раза в неделю. Анти-паттерны: авто-добавление в каналы, запрос
контактов/гео у бота, требование привязки для использования приложения.

## FR-спека (BA-гейт, APPROVE_WITH_SPEC — выполнять точно при реализации)

### FR-1. Привязка

- `POST /users/me/telegram-link-token` (auth): гейт `user.telegram_consent==True` иначе
  403 `telegram_consent_required`; rate-limit cooldown 30с + cap 10/день (Valkey day-bucket,
  паттерн report-quota); токен `secrets.token_urlsafe(32)` → Valkey `tg:link:{token}=user_id`
  TTL 600с; ответ `{deep_link: "https://t.me/<TG_BOT_USERNAME>?start=<token>"}`;
  пустой `TG_BOT_TOKEN` → 503 `tg_bot_disabled` (kill-switch).
- Webhook `/start <token>` в одной DB-транзакции (SELECT FOR UPDATE): токен GET+DEL
  (одноразовость); не найден/просрочен → ответ «Ссылка устарела, открой Профиль →
  Уведомления ещё раз», без мутаций; chat_id активен у другого юзера V → у V
  `chat_id=NULL, state=DISABLED, disabled_at=now()` (строка-аудит остаётся), затем upsert:
  `INSERT ON CONFLICT (user_id) DO UPDATE SET chat_id, state='ACTIVE', linked_at=now(),
  disabled_at=NULL`. Повторный /start тем же чатом → «Уже подключено ✅». Перелинковка
  разрешена безусловно.
- Остаточный риск (принят): пересланная ссылка в чужом ТГ свяжет чужой чат — митигация
  TTL 10 мин + одноразовость + отсутствие ПД в уведомлениях; auth-ставок нет.

### FR-2. Модель

```text
TelegramLink:
  user_id     BigInteger PK, FK users.id ON DELETE CASCADE
  chat_id     BigInteger NULL, UNIQUE          # NULL освобождает слот при релинке
  state       enum TelegramLinkState: ACTIVE|DISABLED|BLOCKED, default ACTIVE
  linked_at   TIMESTAMPTZ NOT NULL now()       # штамп каждого успешного /start
  disabled_at TIMESTAMPTZ NULL
  created_at  TIMESTAMPTZ NOT NULL now()
```

Один chat_id = один активный аккаунт («последний привязавшийся забирает чат», старому — WS
и статус в профиле). Alembic поверх актуального head; регистрация в models/__init__.

### FR-3. Webhook

`POST /tg/webhook/{path_secret}` + заголовок `X-Telegram-Bot-Api-Secret-Token ==
TG_WEBHOOK_HEADER_SECRET` (compare_digest); несовпадение любого → **404** (анти-энумерация,
паттерн D-25/D-63). Обрабатываем: `/start` (FR-1); `/stop` ИЛИ
`my_chat_member.status=='kicked'` → DISABLED + «Уведомления отключены»; прочий message →
заглушка «Я не веду переписку — управляй уведомлениями в приложении SWAP» (≤1/60с на chat_id);
прочие апдейты → 200 no-op; любой exception после auth → лог + 200 (иначе retry-storm);
replay-дедуп `SETNX tg:update:{update_id}` TTL 24ч.

### FR-4. Отправка

`enqueue_telegram_notify(user_id, event_type, text, buttons=None)` → ARQ
`send_telegram_notification` (max_tries=3 точечно). Транспорт `egress.foreign_client` →
`api.telegram.org/bot<TOKEN>/sendMessage`. Перед отправкой перечитать `state` из БД
(DISABLED/BLOCKED → тихий no-op — так «дренируется» очередь после отвязки). 403 → BLOCKED,
не ретраить; 429 → уважать `parameters.retry_after`; прочее → backoff 5/30/120с →
`tg_notif_failed`. Никогда не роняем вызывающий флоу. Тихие часы и батчинг — см. каталог;
Valkey-ключи `tg:batch:req:{item_id}` (окно 300с) и `tg:batch:chat:{deal_id}` (3600с);
для «офлайн» — добавить `ConnectionManager.is_online(user_id) -> bool`.

### FR-5. Точки эмита (файлы/строки на момент спеки)

deal:accepted `api/deals.py:~206` · deal:requested `api/items.py:~307` · deal:completed
`services/deal_service.py:~282` (все settle-пути) · deal:reminder `workers/deal_timeout.py:~77`
(только timepoint 48/71) · item:moderated `services/moderation_service.py:~829` · чат-факт
`api/deals.py:~317`. Кнопки только `url=` deep-link — НИКОГДА `callback_data` с бизнес-эффектом
(write-действия из мессенджера = auth-суррогат, конфликт со 149-ФЗ-рамкой).

**Гэп мобилки (обязательный acceptance):** `RootStackParamList.DealChat` принимает объект
`Deal`, не `dealId` (`mobile/src/navigation/types.ts:23`) — deep-link с холодного старта
сломается. Нужен `{ dealId } | { deal }` с фетчем по id, либо экран-редирект.

### FR-6. Согласие (Цель 8) — зеркало tryon_consent

`User.telegram_consent: bool` (fast-gate) + `UserConsent.telegram: bool` (append-only аудит,
та же миграция) + `POST /users/me/telegram-consent` → `grant_telegram_consent(...)` по
структуре `grant_tryon_consent` (`api/users.py:355-389`). Мобилка вызывает consent-эндпоинт
ПЕРВЫМ, link-token — только после успеха (порядок = acceptance-критерий).

### FR-7. Отвязка

`DELETE /users/me/telegram-link` → идемпотентный 204, `state=DISABLED`, chat_id не обнуляем;
`/stop` — то же; 403 → BLOCKED; удаление аккаунта → CASCADE, без прощальных сообщений.

### FR-8. Аналитика (D-60 emit, no-PD guard: chat_id/имена в props нельзя)

`tg_link_token_issued` · `tg_linked{relink}` · `tg_unlinked{reason: user|stop|blocked}` ·
`tg_notif_sent{event_type}` · `tg_notif_failed{event_type, reason}` · client-tap target
`tg_deeplink_open` (в CLIENT_TAP_TARGETS; мобилка эмитит на deep-link с `?src=tg`).
`tg_notif_delivered` НЕ существует — Bot API не отдаёт delivery/read receipt (сказано PM).

### FR-9. Тесты (`tests/test_telegram_link.py`, Valkey-чистка `tg:*` в conftest)

11 обязательных: токен-флоу + просроченный; идемпотентный /start; конфликт chat_id;
webhook-404 на неверные секреты + update_id-дедуп; 403→BLOCKED; 429 retry_after; тихие часы
(23:30 МСК → defer 08:00); батч 3→1 (N=3); consent-гейт; идемпотентный DELETE + state-перечит
в send; e2e consent→token→/start→deal:accepted→таска→unlink→не шлёт.

### Конфиг

`tg_bot_token=""` (пустой = выключен) · `tg_bot_username` · `tg_webhook_path_secret` ·
`tg_webhook_header_secret` · `tg_send_timeout_sec=15` · `tg_notify_moderated_active=False`.
Prod-guard: token задан → username + оба секрета обязательны.

### Out of scope фазы 1

Платежи целиком (payments.md, фаза 2); промо-рассылки (ФЗ-38); NLP/меню/FAQ в боте;
inline-кнопки действий по сделке (auth-суррогат — запрещено BA+legal); /balance, /buy;
delivery-receipt метрика.

## Тексты согласия (legal-гейт, готовы к вставке при реализации)

### Экран подключения (mobile)

```text
Подключить Telegram?

Сообщим тебе в Telegram, когда твою вещь захотят забрать, тебя выберут
получателем или напишут в сделке — быстрее, чем просто уведомление в
приложении. Передаём только техническую метку чата и сам факт события
(например, «тебя выбрали») — без имён, адресов и текста переписки.
Telegram — зарубежный сервис (провайдер мессенджера, ОАЭ), поэтому это
трансграничная передача данных; вход в аккаунт как и раньше только по
номеру телефона, а отключить уведомления можно в любой момент в профиле.

☐ Согласен(-на) на передачу данных зарубежному провайдеру мессенджера (ОАЭ)

[ Подключить ]   [ Не сейчас ]
```

### Политика конфиденциальности — Цель 8 (полный текст)

```text
### 3.8. Цель 8: Уведомления о событиях сервиса через Telegram (по желанию, трансграничная передача)

Категории ПД: идентификатор чата пользователя в Telegram (chat_id), тип
события (например: «новая заявка», «выбран получателем», «вещь прошла
модерацию», «новое сообщение в чате сделки», «напоминание о встрече»),
название вещи, к которой относится событие. Иные персональные данные (имя,
номер телефона, адрес, точная геолокация, текст сообщений чата) в состав
уведомления не входят.

Правовое основание: согласие субъекта ПД на обработку и трансграничную
передачу (статья 9, статья 12 часть 4 пункт 1 Закона о ПД), выражаемое
отдельным активным действием в момент подключения функции в приложении
(«Подключить уведомления в Telegram»). Функция полностью добровольна и не
влияет на использование иных функций Приложения; отказ не ограничивает
доступ к ленте, публикации вещей, сделкам и чату.

Описание: по желанию пользователя Оператор направляет краткие уведомления
о значимых событиях сервиса в мессенджер Telegram, привязанный к учётной
записи пользователя. Привязка Telegram осуществляется исключительно для
доставки уведомлений и не является способом идентификации или входа в
учётную запись — вход в Приложение всегда осуществляется по номеру телефона
(ч. 10 ст. 8 Федерального закона от 27.07.2006 № 149-ФЗ к данной привязке
не применяется).

Трансграничная передача: уведомление направляется через инфраструктуру
Telegram FZ-LLC (Объединённые Арабские Эмираты) и материнской компании
Telegram Group Inc. (Британские Виргинские острова). Указанные государства
не входят в перечень государств, обеспечивающих надлежащий уровень защиты
ПД, установленный Роскомнадзором. Передача осуществляется исключительно при
наличии отдельного согласия субъекта ПД, полученного в момент подключения
функции.

Срок обработки: до отзыва согласия либо отключения функции пользователем
(отвязка Telegram в профиле Приложения); при отсутствии отзыва — до
удаления учётной записи.

Отзыв согласия: пользователь может в любой момент (1) отвязать Telegram
в профиле Приложения, (2) отправить боту команду /stop, либо (3) написать
на support@swapswap.ru. После отзыва Оператор прекращает направление
уведомлений в срок, не превышающий 30 дней (ст. 21 ч. 5 Закона о ПД); ранее
переданные сообщения остаются на стороне Telegram и регулируются политикой
конфиденциальности Telegram.
```

### Протяжка юр-доков при реализации (чек-лист)

- [ ] Цель 8 → `backend/app/legal/privacy.md` (текст выше).
- [ ] Зеркальная Цель 8 → `backend/app/legal/pd-consent.md` (формат Целей 4/7).
- [ ] Строка в процессорах privacy §7.1 и pd-consent §5.1: «Telegram FZ-LLC (ОАЭ) /
      Telegram Group Inc. (БВО) — доставка уведомлений (трансграничная передача, Цель 8)».
- [ ] pd-consent §4 «Трансграничная передача»: добавить Telegram к Целям 4/7.
- [ ] Пункт в ToS: привязка Telegram ≠ способ идентификации/входа.
- [ ] **Owner: РКН-уведомление о трансграничке (ст. 12) — добавить получателя ДО первой
      боевой отправки.**

## Метрики успеха (PM)

Привязка ≥60% активных за 2 недели · open→app ≥40% (10 мин после уведомления) ·
time-to-handover <24ч · no-show <15% · D7 retention ≥50%. Алерты: open-rate <20% неделю →
переписать тексты; adoption <30% за месяц → чинить онбординг.

## Файлы-опоры для реализации

`backend/app/models/{device_token,user_consent}.py` (паттерны) ·
`backend/app/api/users.py:355-389` (consent) · `backend/app/core/{egress,ratelimit}.py` ·
`backend/app/ws/manager.py` · `backend/app/services/{push_service,analytics}.py` ·
`backend/app/workers/{worker,enqueue}.py` · `mobile/src/navigation/types.ts` (deep-link гэп) ·
[payments.md](payments.md) (фаза 2; набросок `user.tg_chat_id` заменён на TelegramLink).
