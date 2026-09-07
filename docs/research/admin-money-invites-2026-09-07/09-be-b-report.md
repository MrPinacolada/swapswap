# 09 · BE-B — инвайты и именные учётки операторов CRM: что построено

Дата: 2026-09-07. Агент BE-B. Источник требований — `07-decisions.md` (часть B) и
`05-security-design.md` (R-N). Всё новое помечено в коде `D-139 (draft)`.

## Что сделано

**Модели / миграция**
- `app/models/admin_account.py` — `AdminAccount` (`user_id` FK users **RESTRICT** unique, `login`
  unique, `password_hash` nullable, `display_name`, `invited_by`, `invite_id`, `disabled_at`,
  `consent_version`/`consent_at`, `last_login_at`/`last_login_ip`, `updated_at`).
- `app/models/admin_invite.py` — `AdminInvite` (`token_hash` sha256 unique, `label` ≤60,
  `created_by`, `expires_at`, `used_at`, `used_by_account_id`, `revoked_at`, `account_id` для
  re-enroll).
- `app/models/user.py` — `ADMIN_PHONE_PREFIX = "admin:"`, `admin_phone()`, `is_admin_phone()` рядом с
  посевной конвенцией; CHECK `ck_users_admin_phone_is_moderator` (R-22).
- `app/models/enums.py` — шесть значений `AdminAuditAction` (амендмент D-113).
- `alembic/versions/c4d5e6f7a8b9_admin_accounts_invites.py` (down `a2b3c4d5e6f7`): обе таблицы,
  `ADD VALUE IF NOT EXISTS` ×6 отдельными `op.execute`, CHECK. Применена на dev
  (`postgresql+asyncpg://bob@localhost:5432/swap`), `alembic heads` = одна голова `c4d5e6f7a8b9`.

**`core/security.py`**
- `hash_password` / `verify_password` — scrypt `n=2^15, r=8, p=3, dklen=32, maxmem=64 MiB`, соль
  16 байт, формат `scrypt$ln=15,r=8,p=3$<b64url salt>$<b64url dk>`; строка парсится (потолки на
  параметры против OOM из БД), `hmac.compare_digest`, мусор → `False`. `needs_rehash` (R-13).
- `hash_password_async` / `verify_password_async` — `asyncio.to_thread` под `Semaphore(4)`
  (семафор пересоздаётся при смене loop'а — pytest-asyncio).
- `dummy_hash()` — один на процесс (R-18). `check_password_policy` (R-14: 12–128 после NFKC, не
  содержит логин, не равен display_name; без композиционных правил).
- `create_admin_access_token(user_id, *, token_version=0, with_passkey=False)` — `tv` у ВСЕХ
  админ-токенов (R-34); стale-комментарии в `security.py`/`deps.py` убраны.

**Эндпоинты** — `app/api/admin_accounts.py`, `app/schemas/admin_accounts.py`,
`app/services/admin_account_service.py` (контракт ниже).

**Вход** (`api/admin.py`): `AdminLoginIn.login?`; без `login` — прежний супер-путь (только `tv`
добавлен в токен); с `login` — per-IP + per-login окно (`rl:adminlogin:login:{sha256[:16]}`,
10/900 с, считается для любого логина) → выборка → scrypt (dummy на неизвестном) → сравнение →
выдача; один `401 invalid_credentials` на все три исхода; `mfa_required + pending_token` при
ключах, иначе `access_token + must_enroll_passkey=true`. Строка app-лога
`admin login login=<sha256[:8]> ip=… outcome=bad_credentials|mfa|ok_enroll` (R-46).
`verify/begin` и `verify/finish` проверяют `disabled_at` до выдачи (R-32), `finish` пишет
`last_login_at/ip` и кладёт `tv`.

**Гейт** (`api/deps.py`): `get_moderator(request, …)` → после `is_moderator` и jti-денайлиста —
одна выборка `admin_accounts`; `None` → супер-путь `_require_passkey_factor` без изменений;
иначе `disabled_at` → 401; ключей 0 → только `ENROLL_ALLOWLIST` (точные `(method, path)`) иначе
`403 passkey_enrollment_required`; ключи есть и `webauthn ∉ amr` → allowlist или
`401 passkey_required` независимо от `WEBAUTHN_REQUIRED`. `get_superadmin` / `SuperAdminUser`
(R-39: `admin_user_id > 0 and user.id == admin_user_id`, иначе `403 forbidden`).
`passkeys/{id}/disable` у приглашённой учётки — `409 passkey_last_one` на последнем рабочем
ключе (R-29); супер-путь как был.

**Периферия**: `ops._is_moderator` отказывает при stale `tv` и отключённой учётке (R-33);
`GET /users/{id}/public|items` → 404 при `target.is_moderator` (R-56); `pseudonymize_phones` не
трогает `phone LIKE 'admin:%'` (R-21); «Люди» прячут `admin:%` без `?seed=true` (R-59);
`config.py`: `admin_invite_ttl_hours=72`, `admin_login_login_per_window=10`/`_window_sec=900`,
окна preview/accept, `admin_consent_version="v1"`, прод-`warnings.warn` при
`admin_password` без `admin_user_id` (R-40).

## Контракт эндпоинтов (для FE-M)

Все ответы об ошибке — общий формат `{error, message, status_code}`.

```
POST /admin/invites                      [super]   {"label":"Аня"}
  201 {"id":4,"label":"Аня","token":"<43 url-safe>","expires_at":"2026-09-10T12:00:00Z","account_id":null}
       ↑ токен показывается ОДИН раз; ссылка на фронте: https://admin.swapswap.ru/invite#<token>

GET  /admin/invites                      [super]
  200 [{"id":4,"label":"Аня","created_by":28,"created_at":"…","expires_at":"…",
        "used_at":null,"used_by_account_id":null,"revoked_at":null,"account_id":null,
        "status":"pending"|"used"|"expired"|"revoked"}]

POST /admin/invites/{id}/revoke          [super]   → 200 InviteOut (status="revoked"; повтор — идемпотентно)
  409 invite_used (уже принят — отключай учётку) · 404 invite_not_found

POST /admin/invites/preview              [public, rl 10/300с на IP]  {"token":"…"}
  200 {"label":"Аня","expires_at":"…","login":null|"anya","consent_version":"v1"}
       ↑ login ≠ null только на re-enroll (после reset): поле логина read-only
  404 invite_invalid — ОДИН ответ на неизвестный/истёкший/отозванный/использованный

POST /admin/invites/accept               [public, rl 10/300с на IP + 30/300с глобально]
  {"token":"…","login":"anya","display_name":"Аня","password":"…","consent":true}
  201 {"access_token":"…","mfa_required":false,"pending_token":null,"must_enroll_passkey":true}
  404 invite_invalid · 409 login_taken · 409 login_mismatch (re-enroll с чужим логином)
  422 validation_error: consent≠true / логин не `^[a-z0-9_.-]{3,32}$`, из одних цифр,
      зарезервирован (admin root swap seed pseudo purged) / пароль <12 или >128 после NFKC,
      содержит логин, равен display_name. Логин приводится к нижнему регистру.
  После 201: сессия amr=[pwd] годна ТОЛЬКО для GET /admin/me, POST /admin/logout,
  GET /admin/passkeys, POST /admin/passkeys/register/begin|finish; всё остальное — 403
  passkey_enrollment_required. После первого ключа — logout и вход заново (R-27).

POST /admin/login
  {"password":"…"}                       → супер-путь как раньше (+ must_enroll_passkey:false)
  {"login":"anya","password":"…"}        →
    200 {"access_token":"…","mfa_required":false,"pending_token":null,"must_enroll_passkey":true}   (ключей нет)
    200 {"access_token":null,"mfa_required":true,"pending_token":"…","must_enroll_passkey":false}   (ключи есть → verify/begin|finish как у супера)
    401 invalid_credentials — неизвестный логин / отключена / неверный пароль (одно тело)
    429 rate_limit_exceeded — окно IP (10/300с) или окно логина (10/900с)

GET  /admin/me                           [любой модератор; в allowlist enrollment]
  200 {"user_id":41,"display_name":"Аня","login":"anya"|null,"is_superadmin":false,
       "mfa_required":true,"passkeys_enabled_count":0,"amr":["pwd"],"must_enroll_passkey":true}
  супер: login=null, is_superadmin=true, mfa_required = (ключей > 0), must_enroll_passkey=false

GET  /admin/accounts                     [super]
  200 [{"id":1,"user_id":41,"login":"anya","display_name":"Аня","created_at":"…","invited_by":28,
        "invite_id":4,"disabled_at":null,"password_set":true,"consent_version":"v1","consent_at":"…",
        "last_login_at":null,"last_login_ip":null,"passkeys_enabled_count":0,
        "no_passkey_since":"…"|null}]        ← «ключа нет, N дней» считать от no_passkey_since

POST /admin/accounts/{id}/disable        [super] → 200 AccountOut (disabled_at≠null; живые сессии гаснут сразу)
POST /admin/accounts/{id}/enable         [super] → 200 AccountOut
POST /admin/accounts/{id}/reset          [super]
  200 {"account": AccountOut (password_set=false, disabled_at≠null, passkeys_enabled_count=0),
       "invite": {"id":9,"label":"Аня","token":"<один раз>","expires_at":"…","account_id":1}}
  Приглашённый на все супер-ручки — 403 forbidden. 404 account_not_found.

POST /admin/passkeys/{id}/disable · DELETE /admin/passkeys/{id}  — у приглашённой учётки
  409 passkey_last_one на последнем рабочем ключе.
```

Аудит (`admin_audit_log`): `ADMIN_INVITE_CREATED`/`ADMIN_INVITE_REVOKED` (target
`admin_invite`/id, reason=label), `ADMIN_ACCOUNT_CREATED` (moderator_id = НОВЫЙ user, target
`admin_account`/**user_id**, reason `invite:{id}`), `ADMIN_ACCOUNT_DISABLED`/`ENABLED`/`RESET`
(target `admin_account`/user_id). Ни токена, ни пароля, ни хеша ни в одном `reason`.

## Отступления от 05/07 и почему

1. **`DUMMY_HASH` — ленивая функция `dummy_hash()` (`functools.cache`), не константа импорта.**
   Считается один раз на процесс, как требует R-18, но не при импорте: `core.security` импортируют
   воркер, alembic и каждый тестовый процесс — 150 мс scrypt на старте там незачем.
2. **`reset` ставит `disabled_at`** (R-30 перечисляет «ключи off, пароль NULL, bump tv, инвайт»).
   R-31 говорит «снимает `disabled_at`, если он был поставлен reset'ом» — реализовано так; до
   re-enroll учётка честно показана как отключённая + `password_set=false`.
3. **Re-enroll пишет `ADMIN_ACCOUNT_ENABLED` с reason `re-enroll invite:{id}`** (moderator_id =
   сама учётка). Отдельного значения enum для re-enroll в R-44 нет; `ADMIN_ACCOUNT_CREATED` был бы
   ложью (строка не создаётся).
4. **`409 login_mismatch` на re-enroll с чужим логином** — кода нет в 05. Молча игнорировать ввод
   нельзя, 404 `invite_invalid` сжёг бы валидный инвайт легитимного человека. Оракул — только для
   держателя валидного токена (тот же довод, что у `login_taken`).
5. **`target_id` для `admin_account` = `user_id`, не `admin_accounts.id`** — журнал и так ключуется
   по `moderator_id = user_id`; один идентификатор на человека читается проще. В путях ручек —
   `admin_accounts.id` (как в 06 §3.4).
6. **`GET /admin/login` формат логина не валидирует** (422 vs 401 — лишний сигнал); «кривой»
   логин просто не находится и получает тот же 401 после dummy-scrypt.
7. **`delete` ключа у приглашённой учётки** идёт по существующему правилу `delete_key` (H-5): пока
   рабочий ключ один, не удаляется ничего, даже выключенный. Строже R-29, безопасно, не менял.
8. **CHECK на `seed:%`** (вторая половина R-22, «если делается в той же миграции») не добавлял:
   `ck_users_seed_not_moderator` уже держит инвариант по флагам, а лишний CHECK на проде мог бы
   упереться в старую строку.
9. **«Люди» (R-59)**: не «пометка оператор», а исключение `admin:%` под тем же тумблером
   `?seed=true`, что и посевные (`is_moderator` в строке отличает). Минимальная правка, как и
   просили.
10. **R-38 (смена пароля самим админом) не делается** — путь смены пароля = `reset` супером
    (зафиксировать в DECISIONS).
11. `InvitePreviewOut.consent_version` — добавлено сверх R-8, чтобы фронт показывал текст
    согласия той версии, которая запишется в `consent_version`.
12. `AdminMeOut.must_enroll_passkey` — добавлено сверх R-25 (07 просит его в `/me`).

## Тесты

`tests/test_admin_accounts.py` (22) + `tests/test_password_hash.py` (16) — R-61 целиком: гонка
accept (8 параллельных → ровно один 201), токен не в логах (caplog), один 404 на 4 состояния
(тела побайтно равны), один 401 на 3 исхода + dummy-хеш на неизвестном логине (шпион на
`verify_password_async`), окно на логин для несуществующего, event loop не блокируется (шторм 20
входов: `to_thread` ×20, `GET /health` < 0.5 с; отдельно — пик параллельных scrypt ≤ 4 и
heartbeat-лаг < 250 мс), гейт по четырём случаям (а–г), последний ключ приглашённого, disable
гасит живую сессию (+ `ops._is_moderator`), reset → re-enroll тем же `user_id`, супер-путь с
`tv`, `pseudonymize_phones` пропускает `admin:`, публичный профиль/вещи 404, «Люди», список
инвайтов без токена.

Прогон (изолированно: `TEST_DATABASE_URL=…/swap_test_inv REDIS_URL=redis://localhost:6379/3`),
мои файлы + регрессия `test_admin_passkey / test_admin_crm / test_admin_audit / test_admin_users /
test_retention / test_users_geo / test_user_blocks / test_ops`:

```
221 passed, 52 warnings in 31.52s
```

`ruff check` + `ruff format --check` — чисто по всем моим файлам; `mypy app` —
`Success: no issues found in 199 source files` (на момент финального прогона, включая файлы BE-A).

## Открытые вопросы

- **Прод-конфиг WebAuthn до первого инвайта** (06 §7 п.5): для приглашённых ключ обязателен
  всегда → на проде должны стоять `WEBAUTHN_RP_ID`/`WEBAUTHN_ORIGINS` до первого accept, иначе
  enrollment упадёт немым `SecurityError`. Гард в `config.py` висит на `webauthn_required` —
  не трогал (прецедент крэш-лупа).
- **`password_hash` при `disable`** (legal 03 п.3 «имеет смысл занулять») — не зануляю: иначе
  `enable` требует reset. Если владелец хочет минимизацию — делать `disable` = `reset`.
- **DECISIONS.md**: амендмент D-113 (6 действий), R-38 (смена пароля = reset), отступления 2–5
  выше — записать при закрытии эпика (я docs не трогал, кроме этого файла).
- **CRM-токен неотличим от токена приложения** (R-60, техдолг) — не в этом эпике.
