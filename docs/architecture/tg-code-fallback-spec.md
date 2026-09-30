# D-73 (draft) — Telegram-фолбэк доставки кода входа

> **Сверено с кодом 2026-09-29.** Построено целиком (D-73 + амендмент 2026-08-18), с изменениями
> ниже. Код: `backend/app/services/tg_code_service.py`, `backend/app/api/tg.py`,
> `mobile/src/lib/tgCodeFallback.ts`, `mobile/src/screens/auth/CodeScreen.tsx`. Kill-switch
> `TELEGRAM_CODE_FALLBACK_ENABLED` (дефолт `false`; прод-значение в репозитории не записано).
> Исходная причина: Sigma voice «Неудачно» на части номеров (MTS) → юзеры не могут войти.

## Что в коде сейчас иначе, чем здесь

- **Кап на номер 20 в сутки, не 5** (`_TICKET_DAILY_CAP`, инцидент 2026-08-24, docs/BUGFIXES.md).
  Пауза и кап отдают разные ошибки: `tg_cooldown` (429, `retry_after`) и `tg_daily_cap` (429,
  «на сегодня попытки закончились»); мобилка гасит кнопку с обратным отсчётом 30 с.
- **Своё окно по IP** `auth_tgticket_ip_per_window` = 60/час (`config.py`), а не общее с
  `/auth/request-code` (15/час).
- **Вебхук общий с ботом-кассой** (D-55 PR-B2): `api/tg.py` пускает апдейт по двум секретам
  (иначе 404, а не 200), отдаёт его сначала `tg_bot_service` (`link_*`, команды, callback), и
  только потом, при включённом флаге, `tg_code_service`. `/start` без `otp_` получает подсказку
  «Это бот SWAP…».
- **Подделанный контакт жжёт тикет** (`tg:otp:*` и `tg:otpchat:*` удаляются), событие
  `tg_contact_spoofed`.
- **Связка телефон↔chat_id попадает в Postgres.** После доставки кода бот кладёт
  `tg:otplink:{phone}` = chat_id (TTL кода), и `/auth/verify` превращает его в строку
  `telegram_links` (`tg_bot_service.link_after_login`, owner 2026-07-30 в комментариях кода).
  Это расходится с legal-условием «только Valkey, не Postgres» ниже; в DECISIONS не записано.
  Бот при этом молчит до согласия Цели 9 в профиле.
- **Аналитика:** `tg_ticket_issued`, `tg_bot_opened`, `tg_code_delivered`, `tg_phone_mismatch`,
  `tg_ticket_expired`, `tg_code_expired`, `tg_contact_spoofed`. Мобильных
  `tg_fallback_offered/opened` нет.
- **Кнопка появляется двумя путями** (амендмент D-73 от 2026-08-18): на экране кода через ~30 с
  при каналах `voice`/`flashcall`; при `sms_send_failed` (502) экран кода открывается в состоянии
  `sms_failed` и показывает кнопку сразу. `phone_unroutable` (400) ведёт только к тексту про номер.
- **Сессия после явного отказа шлюза (исправлено 2026-09-30).** После фикса H-1 (security review
  2026-08-19) `request_code` при `SmsSendFailed(maybe_delivered=False)` удаляет код, и тикет,
  требовавший живой код, отвечал `400 no_active_code_session` — Telegram-выход не работал ровно при
  явном отказе Sigma. Теперь на этом пути ставится метка `sms:pending:{phone}` (TTL кода): тикет
  выдаётся по коду или метке, а новый код по метке выпускает бот только после сверки контакта
  (`sms_service.code_for_verified_telegram`; метка сгорает GETDEL, под локаутом код не выпускается).
  `verify_code` метку не читает, окно перебора H-1 не открывается. Тесты — `test_sms_service.py`,
  `test_tg_code_fallback.py`.
- **Цель 8** в `backend/app/legal/privacy.md` §3.8 и `pd-consent.md` есть. Бот — `@swap_app_bot` (D-73).
- **Ops:** тот же `setWebhook` обслуживает и кассу бота, поэтому `allowed_updates` обязан включать
  `callback_query` (проверка `tg_bot` в `/health/deep`, `services/ops_service.py`).

## Флоу
1. CodeScreen: через ~30с появляется кнопка «Не дошёл звонок? Получить код в Telegram» (+ подсказка «Откроется Telegram → поделись номером → получишь код»).
2. Тап → мини-шторка согласия (legal: трансграничка, до deep-link, т.к. флоу pre-auth) → `POST /auth/telegram-ticket {phone}` → `{deep_link: "https://t.me/<bot>?start=otp_<ticket>", expires_in: 600}` → `Linking.openURL`.
3. Бот `/start otp_<ticket>` → просит поделиться контактом (`request_contact`). Контакт → проверки → шлёт ТЕКУЩИЙ код текстом. Код вводится руками в приложении (149-ФЗ: бот не авто-логинит).

## Backend FR (BA-гейт, обязательные)
1. Config: `telegram_code_fallback_enabled=False` (kill-switch), `tg_bot_token=""`, `tg_bot_username=""`, `tg_webhook_path_secret=""`, `tg_webhook_header_secret=""` (имена — по D-65 telegram-bot.md). Флаг выкл/пустые креды → 503 `tg_disabled`.
2. `POST /auth/telegram-ticket`: `normalize_phone` из sms_service; активная сессия = существует ключ `SmsService._k("code", phone)` (переиспользовать хелпер!); нет → 400 `no_active_code_session` (не раскрывая регистрацию номера).
3. Рейт-лимиты (эндпоинт pre-auth): per-phone cooldown 30с (SET NX EX) + daily cap 5 (SET-NX→INCR, паттерн sms:cd/req) + per-IP `Window`+`enforce()`+`client_ip()` из core/ratelimit.py.
4. Тикет: `secrets.token_urlsafe(24)` → `tg:otp:{ticket}=phone` TTL 600. Payload `otp_<ticket>` (неймспейс vs будущего `link_` D-65). В ответе НЕТ кода/сырого тикета сверх ссылки.
5. Вебхук `POST /tg/webhook/{path_secret}` + заголовок `X-Telegram-Bot-Api-Secret-Token` == header_secret. Всегда 200 (иначе TG ретраит). Дедуп: `SETNX tg:update:{update_id}` TTL 24ч.
6. `/start otp_<ticket>`: GET (БЕЗ del — идемпотентно) → не найден → «ссылка устарела, запроси код в приложении»; найден → `tg:otpchat:{chat_id}=ticket` TTL 600 + request_contact-клавиатура.
7. Контакт-сообщение: **`contact.user_id == message.from.id`** (анти-спуфинг: форвард чужой контакт-карточки тоже приходит как contact!) И номер (нормализованный, TG шлёт без '+') == тикетному. Burn = атомарный GETDEL `tg:otp:{ticket}` ИМЕННО здесь. Матч → живое чтение `sms:code:{phone}` (attempts/lockout не трогаем); кода нет → «код истёк». Мисматч → burn + отказ без кода.
8. Блок бота: sendMessage 403 → log-only.
9. Логи: код/телефон/тикет — НИКОГДА (маска как в SigmaSmsProvider).
10. Аналитика D-60 (без ПД): `tg_ticket_issued/bot_opened/delivered/mismatch/expired` + мобильные `tg_fallback_offered/opened`.
11. Тесты: флаг-офф 503; нет сессии 400; cooldown; spoofed user_id; burn-on-contact (не на /start); истёкший код; дедуп update_id; happy path (TG API за патчабельным клиентом).

## Legal (обязательные условия)
- Мини-шторка согласия в приложении ДО deep-link (pre-auth, поэтому ConsentGate-паттерн неприменим).
- «Цель 9» в privacy.md (черновик у legal-гейта: аварийная доставка кода, chat_id+телефон от TG для сверки, Valkey-only TTL≤10мин, отзыв = истечение TTL).
- Связка телефон↔chat_id только в Valkey, НЕ в Postgres.
- Ручной ввод кода обязателен (не авто-логин).
- Риск-акцепт владельца по паттерну D-05 (альфа <1000 юзеров); целевое состояние — Telegram Gateway API или RF-SMS.

## PM (UX-правки)
- Копия кнопки тёплая, с именем бота; после тапа — подсказка про «поделись номером».
- Тексты ошибок: мисматч → «Номер не совпадает. Проверь, на какой номер зарегистрирован твой Telegram»; истёк → «Запроси код заново в приложении».
- TTL тикета = TTL кода (600с).
- Метрика-алярм: >50% входов через TG = Sigma сломана, эскалация.
- Записать D-73 в DECISIONS.md при мерже.

## Ops
- setWebhook (однократно): `curl "https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://api.swapswap.ru/tg/webhook/<path_secret>&secret_token=<header_secret>"`.
- Prod .env: 5 переменных из FR-1 + флаг on.
- Отдельно проверить: работает ли вообще SMS-каскад Sigma после фейла звонка (в дашборде должна появляться SMS-строка).
