# HARD RULE #5, еженедельный прогон 2026-10-19, линия «деньги и баллы»

Ревьюер: security-reviewer, skill `engineering-skills:senior-security`.
Объём: весь код `backend/` на `main` = `0de79ea` (16.10), с упором на дифф
`601fafd..main` (350 файлов, +89 156). Режим: только чтение кода и тестов; pytest не гонялся,
внешних и платных вызовов не было, `.env` не открывались. Предыдущие отчёты прочитаны
(08-19, 09-24 promo, 09-24 shop-feed-B); закрытые там находки перепроверены по коду, принятые
риски не переоткрываются.

Каждая находка ниже сверена с реальным путём в коде (file:line) и с тестами, которые держат
инвариант. Где я не уверен, так и написано.

## Что дал skill

- **STRIDE по денежным границам.** Три внешних входа в деньги: вебхук ЮKassa (Tampering/Spoofing,
  закрыт перечитыванием платежа из API и сверкой суммы), вебхук Telegram (Spoofing, два секрета
  через `compare_digest`), публичная форма рефералки (Information disclosure, оракул «номер есть»).
  Repudiation: все ручные движения денег и эмиссии промо пишут `admin_audit_log` в той же
  транзакции. DoS/стоимость: все пользовательские платные пути под дневными капами; единственное
  место без потолка, CRM автопостинга, за учёткой модератора (M-1).
- **OWASP.** A04 Insecure Design (M-1: отсутствие потолка на платных кнопках CRM, по решению
  владельца; M-3: SMS-pumping без подсети и глобального потолка), A01 Broken Access Control
  (M-2 и L-4: `CurrentUser` вместо `ActiveUser` там, где за вызов платим), A05 (L-1:
  `compare_digest` на не-ASCII даёт 500 вместо 404; L-10: у провайдеров нет единого kill-switch).
- **Крипто-паттерны в порядке.** HMAC-SHA256 на отдельных ключах (промо, рефералка, токен
  намерения), AES-GCM с HKDF-производным ключом для кода кампании (`promo_campaign_service.py:95-112`),
  `secrets.token_urlsafe`/`secrets.choice` везде, где нужна непредсказуемость.

## Сводка

| Check | Result | Note |
|-------|--------|------|
| Касса ЮKassa (вебхук, идемпотентность, replay, сумма, клавбек) | PASS | см. §«Держится» |
| Журнал `tryon_credits` | PASS | append-only, лок `(0x55D, uid)`, `idempotency_key` UNIQUE; мутаций `UPDATE/DELETE` по таблице в `app/` нет (grep) |
| Журнал баллов, сделки, D-97 | PASS | без изменений в денежной логике с 08-19, дифф только аналитика (`actor=`) и галки чата |
| Промокоды D-151 / D-166 | PASS | порядок локов, суточные бюджеты раздельные, единый 400 |
| Рефералка D-132 | PASS с замечаниями | L-4, L-5, L-6; награда по умолчанию 0 |
| Telegram-бот (деньги) | PASS с замечаниями | L-1, L-2 |
| Cost amplification (пользовательские пути) | FAIL (MEDIUM) | M-2 (модерация под `CurrentUser`), M-3 (SMS-pumping); остальное под капами, таблица §Cost |
| Cost amplification (CRM автопостинга) | FAIL (MEDIUM) | M-1 |
| Прод-гарды `core/config.py` | PASS с замечаниями | касса, tg, промо, tryon, neuro; у рефералки гарда ключа нет (L-8); единого kill-switch на провайдера нет (L-10) |

## Findings

### CRITICAL
Нет.

### HIGH
Нет.

### MEDIUM

**M-1. Платные кнопки CRM автопостинга доступны любой учётке `ModeratorUser`, а их суточные потолки
по умолчанию 0 = «без потолка».**

Где:
- `backend/app/api/admin_autopost.py:560-585` `POST /admin/autopost/generate` с `out_of_turn=true`:
  гейт `enforce_autopost_out_of_turn` (`core/ratelimit.py:331-337`), дальше `_stylist_pick`
  (`services/autopost/service.py:1738, 1859-1890`) = вызов `claude-opus-5-5`
  (`config.py:173`), списание через `take_autopost_stylist_call` (`stylist.py:956, 1206`).
- `admin_autopost.py:317-347` `POST /posts/{id}/packshot` → `packshots.start`
  (`services/autopost/packshots.py:153-154`) → fashn по вещам образа, `enforce_autopost_packshot_credits`.
- `admin_autopost.py:452-478` `POST /posts/{id}/gpt-image` → `gpt_image.start`
  (`services/autopost/gpt_image.py:451`) → OpenAI `/v1/images/edits` (`gpt_image.py:363`),
  ≈ $0.25 за штуку.
- Потолки: `autopost_out_of_turn_per_day=0`, `autopost_packshot_credits_per_day=0`,
  `autopost_stylist_per_day=0`, `autopost_gpt_images_per_day=0` (`config.py:165-166, 180, 202`),
  и `_take_global_day_amount` при `cap <= 0` не отказывает (`ratelimit.py:312-326`, комментарий
  «владелец 08.10: лимиты ни к чему»).

Сценарий. Приглашённая учётка оператора (D-139) или угнанная сессия модератора жмёт
«Собрать вне очереди» / «Нарисовать GPT» / «Пэкшотить заново» в цикле: каждый вызов — реальный
расход у трёх провайдеров, потолка нет ни на день, ни на учётку, ни на час. Аудит пишется
(`svc._audit`, `packshots.py:170-177`, `gpt_image.py:467`), то есть виден постфактум, а не
останавливает. Сам комментарий в `ratelimit.py:287-290` называет этот риск («угнанная учётка
модератора без потолка выжгла бы кредиты fashn за вечер»), но дефолт его снимает.

Почему MEDIUM. Нужна учётка модератора (вход с passkey, D-87), прямой эксплуатации снаружи нет.
Но это тот же класс, что M-4 от 24.09 (бюджет кадров Shop), который тогда перевели на
`SuperAdminUser` + аудит. Решение владельца «без лимитов» зафиксировано только комментарием в
коде; живые значения в Coolify отсюда не видны.

Правка (любой из вариантов, в порядке дешевизны):
1. Поставить в прод-env ненулевые `AUTOPOST_*_PER_DAY` (код уже готов, 429 `autopost_quota`).
2. Прод-предупреждение в `_forbid_insecure_prod`, чтобы «0» был осознанным:
   ```python
   if self.autopost_enabled and not (self.autopost_gpt_images_per_day and self.autopost_packshot_credits_per_day and self.autopost_stylist_per_day):
       warnings.warn("AUTOPOST_*_PER_DAY=0 in prod: paid CRM buttons have no ceiling", stacklevel=2)
   ```
3. `SuperAdminUser` на `/gpt-image` и `/packshot` (как у `PUT /admin/shop/frames`), оставив
   модераторам бесплатные правки текста и очереди.

Если владелец принимает риск, записать это в `docs/DECISIONS.md` как явное решение, а не
комментарий в `ratelimit.py`.

**M-2. Временно забаненный пользователь запускает платную лестницу модерации: `POST /items` и
`POST /items/{id}/resubmit` стоят на `CurrentUser`, а не `ActiveUser`.**

`backend/app/api/items.py:277` (`create_item`) и `:394` (`resubmit_item`): `user: CurrentUser`.
`get_active_user` (`api/deps.py:234-239`) единственный проверяет `banned_until`. Соседний
`report_item` (`items.py:934`) стоит на `ActiveUser` с комментарием «security-gate: a temp-banned
user (D-22) can't drive paid re-checks», а `api/vision.py:39-40` утверждает, что «items.py — тот же
контур уже закрыт от временно забаненных», и это неверно для создания и пересдачи. Та же находка,
что M-7 от 08-19 (тогда закрыли `wardrobe` и `vision`, сюда не донесли).

Сценарий. Аккаунт, забаненный по D-22 за фрод, продолжает заливать вещи: каждая — текст-скрин
Haiku плюс до шести vision-вызовов (`services/moderation_service.py:75, 455`), 30 вещей в сутки
(`items_max_uploads_per_day`, `config.py:677`) плюс пересдачи. Сделать с вещью он ничего не может
(заявки и приём на `ActiveUser`), то есть вызовы заведомо впустую. Деньги ограничены капом, но
это именно тот профиль, которому платить незачем.

Правка: `user: ActiveUser` в обеих ручках (два слова) и поправить комментарий в `vision.py:40`.
Тест: забаненный → 403 на `POST /items`, истёкший бан снова пускает (как в
`test_vision_detect.py` для M-7).

**M-3. `POST /auth/request-code` открыт для SMS-pumping: окно по точному IP, без подсети, без
глобального потолка, без капчи.**

`backend/app/api/auth.py:62-73`: единственный pre-auth гард — `rl:reqcode:ip:{ip}` по точному
адресу, 15/ч (`config.py:1089-1090`); `ip_bucket` (/24, /64), который есть у рефералки, вывоза и
анкеты, здесь не используется. Дальше только пер-телефонные гарды в `sms_service.py:249-260`
(кулдаун 60 с, `sms_max_requests_per_day=3`). Глобального дневного потолка на отправки нет ни в
`auth.py`, ни в `sms_service.py` (grep `global`, `captcha` пуст). Каждая проходящая отправка —
платный вызов Sigma (голосовой звонок или SMS).

Сценарий. Один /64 IPv6 (выдаётся провайдером бесплатно) даёт неограниченно «разных» адресов для
точного ключа; список из N чужих номеров × 3 в сутки = 3N платных звонков в день, пока кто-то не
посмотрит в счёт Sigma. При `TRUST_PROXY_HEADERS=false` (08-19 H-6, только warning) адрес ещё и
подставляется заголовком. У вывоза (D-78), рефералки и анкеты этот же класс закрыт тройкой
«адрес → подсеть → глобальный день»; у входа, где цена каждого запроса выше, его нет.

Почему MEDIUM, а не HIGH: ущерб ограничен счётом Sigma и 3 звонками на номер, выручки
атакующему нет (премиум-SMS не используется), кода он не видит (08-19 H-1 закрыт). Пересекается с
линией auth — если она уже выписала эту находку, оставить одну.

Правка (`api/auth.py`):
```python
await enforce(redis, [
    Window(f"rl:reqcode:ip:{ip}", s.auth_reqcode_ip_per_window, s.auth_reqcode_ip_window_sec),
    Window(f"rl:reqcode:net:{ip_bucket(ip)}", s.auth_reqcode_subnet_per_day, 86_400),
])
await _enforce_global_day(redis, _day_key("rl:reqcode:global"), s.auth_reqcode_global_per_day)
```
Числа по аналогии с рефералкой (`referral_subnet_per_day=120`, `referral_global_per_day=1000`).
Выше глобального потолка — капча на запрос кода (виджет уже есть, `captcha_service.py`).

### LOW

**L-1. `hmac.compare_digest` на не-ASCII строке бросает `TypeError`, вебхуки отвечают 500 вместо 404.**
`backend/app/api/tg.py:56-62` (до `try` на :63) и `backend/app/api/billing.py:124-128`.
Проверено: `hmac.compare_digest('é', 'x')` → `TypeError: comparing strings with non-ASCII characters
is not supported`. Путь `/tg/webhook/%C3%A9` или заголовок `X-Telegram-Bot-Api-Secret-Token` с
байтом > 0x7F даёт 500 (генерического обработчика `Exception` в `core/errors.py` нет), а должен
давать тот же 404, что и неверный секрет. Эффект: оракул «секрет задан» (пустой секрет
короткозамыкает в 404 до сравнения) и строка `exception` в логе на каждый такой запрос. Правка:
```python
if not path_secret.isascii() or not header.isascii():
    raise HTTPException(status_code=404)
```
или сравнивать байты: `hmac.compare_digest(path_secret.encode(), s.tg_webhook_path_secret.encode())`.
Тела вебхуков без лимита размера на уровне приложения (`request.json()`), держит только прокси.

**L-2. Гейт D-171 «бонус за бота только не на Android» решается значением, которое присылает клиент.**
`backend/app/services/tg_bot_service.py:599-608` (`bot_bonus_allowed(owner.last_platform)`, а
`users.last_platform` пишется пакетом аналитики с клиента) и `:648-679` `grant_bonus_on_consent(...,
body.platform)` из `backend/app/api/users.py:634`, где `TelegramConsentIn.platform` — поле «аудит,
не логика» (`schemas/user.py:191-213`). Android-клиент с `platform: "ios"` получает +2 TRYON
(`tryon_bot_bonus_credits`, ≈ $0.15 у fashn). Один раз на chat_id (`TgBonusChat`) и на
`botbonus:{uid}`, нужен живой Telegram, так что ферма дороже выигрыша. Правка: либо принять
риск записью в D-171, либо не давать бонус при `platform is None`/неизвестной и брать платформу
из серверного источника (пакет `app_version` при входе), а не из тела согласия.

**L-3. Fallback по `metadata.payment_id` перезаписывает уже заданный `Payment.yookassa_id`.**
`backend/app/services/billing_service.py:862-890`: если лукап по `yookassa_id == obj_id` пуст, а
`metadata.payment_id` указывает на наш платёж, которому ранее присвоен ДРУГОЙ `yookassa_id`, он
молча затирается, и `_process_refund` (единственный лукап по `yookassa_id`, `:744`) потеряет цель
для возврата по старому id. Создать второй платёж ЮKassa с чужой `metadata` можно только с
merchant-кредами (наш `Idempotence-Key = payment_id` второй платёж из нашего кода не даст), поэтому
только целостность. Правка:
```python
if payment.yookassa_id not in (None, obj_id):
    _log.error("billing: payment %s already bound to %s, webhook for %s ignored", payment.id, payment.yookassa_id, obj_id)
    return None
```

**L-4. `POST /referrals/confirm` и `/decline` на `CurrentUser`, а не `ActiveUser`.**
`backend/app/api/referrals.py:191, 202`. Забаненный приглашённый подтверждает связь, и пригласившая
получает `REFERRAL_REWARD` (`referral_service.py:402-410`); в `_decide` проверяется бан только
пригласившей (`:316-321`). При `referral_reward_points=0` (дефолт) стоимость ноль. Правка:
`user: ActiveUser` на обеих ручках.

**L-5. `claim-phone`: last-click-wins позволяет перехватить чужую ждущую заявку.**
`backend/app/services/referral_service.py:196-221` (`ON CONFLICT DO UPDATE` по `phone_hmac`).
Кто знает незарегистрированный номер подруги, отправляет его с СВОИМ токеном и забирает будущую
награду себе. Осознанная семантика «как у Google Play», награда 0, квоты и капча стоят
(`api/referrals.py:119-156`). Только к сведению; если награду включат, стоит не перезаписывать
заявку моложе N часов.

**L-6. Тайминговый оракул «номер зарегистрирован в SWAP» на публичной `claim-phone`.**
`backend/app/api/referrals.py:168-176`: ветка «номер известен» возвращает после SELECT, ветка
«неизвестен» делает ещё INSERT/UPSERT + commit. Квоты тратятся одинаково (это проверено и держится),
но разница времени ответа измерима. Держат IP-окна 3/5 мин и 40/сутки плюс капча. Правка: в
известной ветке делать холостую запись той же стоимости или floor-sleep, как предлагалось для промо L-1.

**L-7. Повторная выдача стартовых бонусов после удаления аккаунта.** После 30 дней псевдонимизации
(`workers/retention.py`, D-33) тот же номер заводит новый `user_id`, и `signup:{uid}` (20 баллов),
`welcome:{uid}` (3 примерки), `botbonus:{uid}` (2 примерки, chat_id при этом уже сожжён в
`TgBonusChat`, так что бот-бонус второй раз не даст) выдаются заново; псевдо-хэш при регистрации не
ищется. Тот же класс, что промо L-3 (принят 24.09). Только к сведению.

**L-8. Рефералка: прод-гарда на `REFERRAL_PHONE_HMAC_KEY` нет, `REFERRAL_CLAWBACK` только в enum.**
`core/config.py:358, 346`; в `_forbid_insecure_prod` рефералка не упоминается. Пустой ключ честно
выключает ветку (`referral_service.py:62-69`), короткий ключ пройдёт. `PointsTxType.REFERRAL_CLAWBACK`
нигде не пишется (grep по `app/`), админ-ручки отзыва награды нет. При награде 0 это не деньги;
перед включением `REFERRAL_REWARD_POINTS > 0` завести гард длины ключа (как у промо, `config.py:2329`)
и решить, нужен ли клавбек.

**L-9. Неудачная примерка вещи возвращает и кредит, и слот дневного капа; на пути `item_id` нет
окна в минуту.** `backend/app/api/tryon.py:311-314` (`revert_spend` + `redis.decr(day_key)`) по
любому `BaseException`, включая `TryOnError` после того, как fashn принял задачу
(`services/tryon.py:295-312`: `failed`/`canceled`/наш дедлайн). Окно 6/мин, 60/сут стоит только на
пути `product_id` (`tryon.py:199-206`). Итог: число неудачных отправок в fashn на человека в сутки
не ограничено ничем, кроме баланса (который не тратится). По комментарию `packshot.py:63-67`
fashn списывает кредит за задачи, вышедшие по таймауту; за явные `failed` — нет. Намеренно вызвать
таймаут трудно, поэтому LOW. Правка: применять `tryon_target`-окно к обоим путям и завести
отдельный счётчик неудач (например, 10/сутки), который на провале не возвращается.

**L-10. У провайдеров нет одного авторитетного kill-switch.** `NEURO_PROVIDER=stub` гасит модерацию,
текст-скрин и канарейку, но не стилиста (`services/autopost/stylist.py:907-910` смотрит только
`autopost_stylist_enabled` + `neuro_api_key`; флаг по умолчанию `True`, `config.py:172`) и не кадры
Shop (`services/shop_frames.py:1318`). `TRYON_PROVIDER=disabled` не гасит пэкшоты fashn
(`services/packshot.py:322-326`, свой флаг `BG_REMOVAL_PACKSHOT_ENABLED` на том же ключе), и
прод-гард `TRYON_NO_TRAIN` (`config.py:2237`) при этом не срабатывает. `SHOP_FRAMES_ENABLED=false`
перекрывается бюджетом из CRM (`shop_frames.py:1385-1391`, by design, `SuperAdminUser` + аудит).
Единственная аварийная остановка Anthropic или fashn целиком — убрать ключ из env. Записать в
`docs/operations/` как runbook; прод-гарда здесь не нужно, нужна одна строка документации.

**L-11. Стилист повторяет запрос к Opus при `ReadTimeout`, списав одну единицу бюджета.**
`backend/app/services/autopost/stylist.py:649-664`: `except httpx.TransportError: continue` на две
попытки, при этом `take_autopost_stylist_call` списан один раз (`:956`). Первый запрос у Anthropic
мог быть обработан и оплачен. `gpt_image.py:374-377` сознательно не повторяет на `ReadTimeout`.
Правка: исключить `httpx.ReadTimeout` из повтора, как у gpt-image.

Заметки без severity (из подлинии, перепроверены по коду):
- Ручная примерка образа и отрисовка образа дня одного человека не делят лок
  (`workers/look_tryon.py:541-550` против `:589-611`): две цепочки одновременно, fashn по
  замеру 25.08 списывает за брошенную по таймауту (`:579-584`). Редко, деньги платформы.
- ARQ `max_tries=2` (`worker.py:280`, `run.py:83`): задачи gpt-image и пэкшота проверяют только
  актуальность токена; убитая посреди запроса задача при повторе может заплатить второй раз без
  второй единицы бюджета. Не проверено поведением arq при отмене.
- `fashion_trends_tick` при ошибке источника не помечает задачу и повторяет ежечасно
  (`services/fashion/collect.py:156-159, 235-238`), потолок 90/120 вызовов за тик держит.
- Погода: на ошибке провайдера короткий негативный кэш не ставится, single-flight нет
  (`services/weather.py:527-541`); при простое OpenWeather каждый промах кэша — новый вызов.
- Отрисовка образа дня на стоковой модели отправляет фото вещей человека в fashn без
  трансграничного согласия (`services/tryon_model.py:102-103`) — не деньги, 152-ФЗ; передано линии
  «данные и ПД».

## Cost amplification: кто может заставить нас платить

| Путь | Auth | Что платим | Потолок (file:line) | Итог |
|---|---|---|---|---|
| `POST /tryon` | `ActiveUser` (`api/tryon.py:158`) | fashn | согласие :177; баланс :187; `tryon_target` 6/мин, 60/сут :200; день 30 :243-248; SPEND до вызова :252, revert :312 | ок |
| `POST /wardrobe/looks/{id}/tryon` | `ActiveUser` (`api/wardrobe.py:1476`) | fashn ×≤4 | согласие :1500; 402 :1511-1525; `look_tryon_daily_cap=20` :1532; in-flight лок :1535; квота/LOOK :1564-1583 | ок |
| образ дня (`run_daily_look_render`) | внутр. | fashn ×≤4 | `daily_look_renders_max_per_day=3` (`wardrobe.py:854`, `config.py:834`) | ок |
| `POST /wardrobe/items` (своя вещь) → пэкшот | `ActiveUser` | fashn ~6 ₽ | согласие (`workers/wardrobe.py:81-83, 139`); `wardrobe_own_uploads_max_per_day=30` (`config.py:801`); товар с готовым пэкшотом бесплатен :101-102 | ок |
| `POST /vision/detect` | `ActiveUser` (`api/vision.py:41`) | Haiku | согласие :53; `vision_detect_max_per_day=60` :85 | ок |
| `POST /items`, `/items/{id}/resubmit` → модерация | **`CurrentUser`** (`api/items.py:277, 394`) | Anthropic: Haiku + ≤6 vision за проход | согласие :307, :416; `enforce_upload_quota` (:321, :417), 30/сут (`config.py:677`), пересдач 3 | **M-2** |
| `POST /items/{id}/report` → ремодерация | `ActiveUser` (:934) | Anthropic ×1 | 20/сут на человека, 3 разных жалобщика, раз в 7 дней на вещь | ок |
| `POST /auth/request-code` (pre-auth) | нет | SigmaSMS (звонок/SMS) | 15/ч по точному IP (`auth.py:62-73`); 60 с + 3/сут на номер (`sms_service.py:249-260`); глобального потолка и подсети нет | **M-3** |
| `POST /promo/redeem` | `ActiveUser` | только БД | 5/ч, 20/сут, блок после 10 неудач (`ratelimit.py:1308-1353`, MULTI) | ок |
| `/moodboard/*` (публично) | нет | SmartCaptcha только; платных провайдеров в `moodboard_service.py` нет (grep) | honeypot + IP + /24 + глобальный день (`ratelimit.py:655-…`) | ок |
| `/billing/nudge` | `CurrentUser` | Telegram (бесплатно) | 20/ч, 1/сутки на кошелёк внутри | ок |
| `shop_frames_tick` крон | — | Anthropic | `shop_frames_daily_cap=2000` (`config.py:1654`) + USD-бюджет `SuperAdminUser` (закрыто 24.09) | ок |
| `fashion_trends_tick` (ежечасно) | — | DataForSEO, Wordstat | крон, `rebuild` только `SuperAdminUser` (`admin_fashion.py:88-89`) | ок |
| `autopost_generate_daily` 04:09, `_deals` | — | Opus ×1, fashn, gpt (если `auto`) | расписание; `autopost_deal_drafts_per_day=3` | ок |
| `/admin/autopost/generate out_of_turn`, `/packshot`, `/gpt-image` | `ModeratorUser` | Opus, fashn, OpenAI | капы = 0 по умолчанию | **M-1** |
| `/health/deep` | аноним по статусу | Anthropic | закрыто 08-19 (6/60 на IP, single-flight) | ок |

Kill-switch'и и прод-гарды: `tryon_provider=disabled`, `neuro_provider=stub`, `billing_enabled=false`,
`autopost_enabled=false`, `autopost_gpt_image_enabled=false`, `promo_enabled=false`,
`moodboard_enabled=false` (все `core/config.py`). Прод-гарды на креды и `no_train` для tryon и
neuro: `config.py:2195-2247`; касса `:2250-2265`; tg-секреты `:2273-2283`; промо-ключ `:2329`.
У OpenAI/gpt-image прод-гарда нет намеренно (`config.py:196-198`: чужое значение закрывает кнопку
409, не роняет старт).

## Проверено и держится

**Касса ЮKassa (D-55).** Вебхук за секретом пути через `compare_digest` (`api/billing.py:124-128`),
телу не верит: `obj_id` сверяется с `[A-Za-z0-9-]{1,64}` до любого использования (SSRF M-2 от
08-19 закрыт, `billing_service.py:59, 836-843`), платёж перечитывается из API, сумма и валюта
сверяются со снапшотом (`:577-599, 670-679`), только `succeeded` зачисляет. Идемпотентность:
`purchase:{payment_id}` + `refund:{refund_id}` + `Payment.yookassa_id UNIQUE`; replay вебхука
no-op (`test_webhook_credits_exactly_once`). Порядок «лок → перечитать строку FOR UPDATE → guard'ы
→ запись» и в `_settle_payment` (`:656-658`), и в `_process_refund` (`:754-757`); MED-1 от 08-19
(зачисление за возвращённые деньги) закрыт через `refunded_amount` самой ЮKassa (`:643-651`),
тест `test_reconcile_refuses_payment_yookassa_reports_as_refunded`. Клавбек не уходит в минус
(`max(0, min(share, unspent, balance))`, `:771`), доли считаются нарастающим итогом (`:766-768`),
лоты проигрываются по `id` (`:304`). `reconcile_payments` идемпотентен с вебхуком, крон каждые
5 мин (`worker.py:231`), сбой уведомления не рвёт батч (`billing_reconcile.py:51-62`).
`create_payment`: цена и размер только из `billing_products`, `product_key` валидируется (`:442-444`),
`channel` — `Literal` (`schemas/billing.py`), 10/ч на человека (`api/billing.py:98`), анти-дабл-сабмит
15 мин, HTTP вне транзакции (`:474`). `/admin/billing/adjust`: `SuperAdminUser`, ±1000, идемпотентно
по тикету без id модератора, аудит с балансом до/после (`admin.py:1309-1344`, `billing_service.py:1025-1076`).
`request_key` для SPEND — `uuid4().hex` на сервере (`tryon.py:251`, `wardrobe.py:1581`), клиент
его не задаёт, повтор ключа невозможен.

**Журнал баллов.** `points_service.py` без изменений: лок → идемпотентный short-circuit → пересчёт →
overdraft-reject → `ON CONFLICT DO NOTHING`. `test_points_service.py` держит все четыре инварианта.
`UPDATE/DELETE` по `points_transactions`/`tryon_credits` в `app/` нет (grep). Минтят баллы только
`SIGNUP_BONUS` (`auth_service.py:72`), `PROMO`, `REFERRAL_REWARD`; остальное зеро-сумма между
сторонами сделки (HOLD −p получателю, CREDIT +p отдающей). Пост-спор: DEBIT с полом на нуле под
локами обоих в порядке id (`deal_service.py:771-792`). Гард D-97 под advisory-локом получателя после
Item-row (`:255-270`), `uq_deal_live_item` ловится через SAVEPOINT (`:276-293`). Дифф
`deal_service.py` с прошлого прогона — только `actor=` в аналитике, галки прочтения (D-174, без денег)
и `reset_crowd` при возврате вещи модератором.

**Промокоды.** Одноразовые: строка кода `FOR UPDATE` → user-лок → `(0x151, 0)`; кампании: user-лок →
«уже гасил?» → строка кампании `FOR UPDATE` → `(0x151, 1)`; встречного ожидания нет, цикла нет
(тест `test_single_code_and_campaign_in_parallel_no_deadlock_lifetime_holds`). Суточные бюджеты
раздельные через `LIKE 'promo:%'` и `LIKE 'promo\_campaign:%' ESCAPE` (`promo_service.py:124-131`,
`promo_campaign_service.py:125-135`), пожизненный потолок общий (`_user_lifetime`). Часы транзакции
`select now()` (L-2 от 24.09 закрыт). Лимитер на `INCR`+`EXPIRE NX` в MULTI (M-1 от 24.09 закрыт),
503 `promo_busy` не считается неудачей (`api/promo.py:33-38` ловит только `PromoInvalid`).
Код кампании в БД только HMAC + AES-GCM, показ в CRM — отдельный POST с аудитом (`:383-406`), все
ручки `SuperAdminUser`, `no-store`.

**Telegram-бот.** Два секрета через `compare_digest`, прод-гард ≥16 при заданном токене
(`config.py:2273-2283`). Дедуп `update_id` через `SET NX` на сутки (`tg_bot_service.py:519-521`).
Токен привязки одноразовый `GETDEL` (`:550`), владелец `FOR UPDATE` и проверка `deleted_at`
(`:561-563`), релинк гасит старого без бонуса, бонус только при новом `chat_id` И `botbonus:{uid}`
(`:600-608`), таблица `TgBonusChat` переживает отвязку. `/buy` создаёт только PENDING-платёж через
тот же `create_payment` с валидацией `product_key` (`:749-761`), денег не двигает. Удалённому
аккаунту бот не отвечает (`_user_by_chat` с `deleted_at IS NULL`, `:336-348`).

**Рефералка.** Сырой номер нигде не хранится, HMAC на отдельном ключе; `confirm`: заявка
`FOR UPDATE` → `UNIQUE(invitee_user_id)` → advisory-лок пригласившей ДО подсчёта капа
(`referral_service.py:313-336`) → `referral:{id}`; кап скользящие 24 ч; заявка только
`created_at < user.created_at` (старый пользователь не «переоформляется», `:240-261`). Отказ
удаляет строку и `SREM` из квоты. Публичная форма: honeypot, капча, IP/подсеть/глобальные окна,
тихий потолок на токен, SMS не шлёт.

**Открытые пункты прошлых отчётов.** 08-19 §3.3: MED-1, M-2, M-1, M-9, M-8, M-4, M-6 — закрыты в
коде (проверено). 24.09 promo: M-1, M-2, L-2, L-6, L-7 закрыты; L-1, L-3, L-4, L-5 остаются
принятыми. 24.09 shop-feed-B: M-1…M-4 и «shop_out ↔ wardrobe_items» закрыты.

## Не покрыто тестами (к сведению tester)

Самореферал второй SIM; повторный реферал того же номера после удаления и 30 дней; отсутствие
клавбека рефералки; прод-гард ключа рефералки; не-ASCII секрет в пути/заголовке вебхуков;
повторная выдача `welcome:`/`signup:` после псевдонимизации; тайминг `claim-phone`; бонус бота
при `platform: "ios"` с Android; `/admin/autopost/*` при капах 0 (сейчас тесты проверяют только
ненулевой кап); забаненный на `POST /items` и `/resubmit` (403); `request-code` с ротацией
адресов внутри одной /64 и глобальный потолок отправок; неудачная примерка вещи не возвращает
слот бесконечно.

## Verdict

**security approve** для линии «деньги и баллы»: 0 CRITICAL, 0 HIGH, 3 MEDIUM, 11 LOW.

Условия: M-2 — правка в два слова (`ActiveUser`), влить в этот же заход; M-3 — закрыть до
следующей рекламной волны на установку (поток новых номеров и есть сценарий атаки), либо линия
auth уже несёт эту находку; M-1 — владельцу либо проставить `AUTOPOST_*_PER_DAY` в проде, либо
письменно принять «без потолка» в `docs/DECISIONS.md`. L-1 и L-4 — правки в одну строку, стоит
влить вместе со следующим касанием `api/tg.py`, `api/billing.py`, `api/referrals.py`.
