# BUGFIXES — пострелизный полишинг (диктовка владельца)

> Лог багов/правок, надиктованных владельцем после закрытия MVP (все 8 спринтов 🟢).
> Формат: **наблюдение → где в коде → вероятная причина → класс → гейты**.
> Класс: 🐞 баг (правим сразу) · 🎨 визуал (HARD RULE #3 `impeccable`) · ✨ фича (HARD RULE #1 gate перед кодом).
> Статус: ⬜ записано · 🔧 в работе · ✅ исправлено.

---

## B-01 ✅ 🐞 — не выбирается город из шторки (не реагирует)

**Две сложенные причины** (диагностировано по логам работающего бэка):

1. **Тач не доходил.** Строки шторки использовали `Pressable` из `react-native` внутри `BottomSheetScrollView` — жест-хендлер @gorhom/bottom-sheet перехватывает тач. → заменил на `TouchableOpacity` из `@gorhom/bottom-sheet`. После фикса в логах появился `PATCH /users/me` (тап ожил), но с кодом **401**.
2. **Протухший токен + проглоченный 401 (корневая причина).** Логи: `GET /geo/cities` → 200 (без авторизации, поэтому города видны), а `PATCH /users/me`, `GET /users/me`, `GET /points/balance` → **401** (access-токен истёк ~6ч назад, `exp` в прошлом). В `pick()` 401 глотался `catch {}` → «ничего не происходит». Та же причина — пустой баланс (B-02) и «не выбран».
   - Клиент **не выкидывал** на 401: обрабатывался только `403 account_deleted`. → добавил `setAuthExpiredHandler`: 401 при наличии токена → `signOut` → экран телефона. ([client.ts](../mobile/src/api/client.ts) + [auth.ts](../mobile/src/store/auth.ts)).
   - **WS-шторм:** `/ws` бесконечно реконнектил протухший токен (403 каждые 3с). → экспон. backoff в [socket.ts](../mobile/src/ws/socket.ts) + `signOut → token=null → disconnectWs` через `useRealtime`.

- **Инфра:** прогнал миграции (`c5e2d9b7a1f3 → b2c3d4e5f6a7`, dev DB была на Sprint 3), переподнял бэк с правильным `DATABASE_URL=bob@localhost/swap`, выдал свежий 30-дневный dev-токен в `mobile/.env`.
- **Проверено curl с валидным токеном:** `GET /users/me` 200, `GET /points/balance` 200 (`available:300`), `PATCH /users/me {district:"Москва"}` 200.
- **Файлы:** [GeoPicker.tsx](../mobile/src/components/feed/GeoPicker.tsx), [client.ts](../mobile/src/api/client.ts), [auth.ts](../mobile/src/store/auth.ts), [socket.ts](../mobile/src/ws/socket.ts). tsc strict 0 / eslint 0.
- **Гейты:** нет (багфикс; контракт access+refresh уже в дизайне — 401→relogin его лишь дореализует на клиенте).

## B-07 ✅ 🐞 — нет refresh-флоу: токен живёт 30 мин и сессия просто умирает

**✅ Реализовано (гейты: `license-engineer` approve + `security-reviewer` REVISE→reworked):**

- **Бэк:** `POST /auth/refresh` с **ротацией** (новый refresh каждый раз) + **reuse-detection** (Valkey `rt:spent:{jti}`; повтор spent-jti → `token_version += 1` → вся семья отозвана, 401 `token_reuse`); `User.token_version` (миграция `d4e5f6a7b8c9`); refresh-payload `jti`(uuid4)+`tv`, PII-free; re-check `deleted_at` (403); per-IP rate-limit; `RefreshOut` без login-only полей. **180 тестов** (+6 в `test_refresh.py`), mypy/ruff чисто. Curl: валид→200 rotated, replay→401 `token_reuse`.
- **Mobile:** refresh в `expo-secure-store` (`WHEN_UNLOCKED_THIS_DEVICE_ONLY` — без iCloud-синка, license-must); **single-flight** refresh-on-401 + **один retry** в [client.ts](../mobile/src/api/client.ts); wipe при `signOut`; **cold-start restore** (живой refresh → сессия восстанавливается, не падаем на экран телефона) + splash-гейт. tsc/eslint 0.
- **Owner-follow-up (legal):** абзац в Политику про on-device хранение токена (финал — `legal-advisor`).
- **Security carry-forward (pre-launch, НЕ блокеры — sign-off 0C/0H):** M-1 rate-limit по `X-Forwarded-For` за прокси (сейчас raw `client.host` → за nginx схлопнется в один бакет); M-2 analytics-эвент `refresh_token_reuse` (наблюдаемость кражи); L-1 `Field(max_length=4096)` на `refresh_token`.

- **Наблюдение (из B-01):** бэк выдаёт `refresh_token` в `/auth/verify`, но мобила его **выбрасывает** ([auth.ts setSession](../mobile/src/store/auth.ts) хранит только `access_token`), и **эндпоинта `/auth/refresh` нет** на бэке. Access-TTL = 30 мин (`access_token_ttl_min`) → каждые 30 мин юзера будет выкидывать на экран телефона.
- **Сейчас (B-01):** 401 → forced re-login (не молчит, но и не бесшовно). Для прода 30-мин ре-логин = плохой retention.
- **Нужно:** `POST /auth/refresh` (redeem refresh → новый access) + хранить refresh в `SecureStore` + авто-refresh-on-401 с одним retry в [client.ts](../mobile/src/api/client.ts) (вместо signOut, signOut только если refresh тоже протух).
- **Класс:** 🐞 баг (дореализация заявленного access+refresh).
- **Гейты:** refresh-хранилище = сессионные данные → лёгкий чек `security-reviewer` (где хранить refresh, ротация). Не экономика, не ПД-расширение.

## B-08 ✅ 🐞 — consent показывался на каждом входе/выходе, а не один раз

- **Наблюдение (владелец):** тап «Выйти» → consent-экран. Согласие должно браться один раз, не на каждом логине.
- **Причина:** [RootNavigator](../mobile/src/navigation/RootNavigator.tsx) гейтил consent на `signedIn === false` + согласие собиралось внутри `/auth/verify` → переспрос на КАЖДОМ входе/выходе/протухшем токене.
- **Дизайн (директива владельца):** логин всегда первым (код шлём всем → нет enumeration), consent — ПОСЛЕ логина, блокирующий гейт, живёт через перезагрузки, пока не подан; returning-юзер с актуальной версией его не видит. Зафиксировано как **[D-28a](DECISIONS.md)**.
- **Гейты (HARD RULE #1, оба `approve_with_changes`):** `legal-advisor` — аутентификация по номеру = **ст. 6 ч.1 п.5** (договор), НЕ ст.9; `phone_pd` больше не блокирующий; нужен гео-гард. `business-analyst` — `consent_required` из `/users/me` + `TokenOut`, эндпоинт `/users/me/consent`, навигатор-гейт. + `ux-researcher` (mobile-спека).
- **Реализация:**
  - Бэк: `verify` без consent (+ `TokenOut.consent_required`); новый `POST /users/me/consent`; `UserRead.consent_required/consent_version`; гео-гард `422 geo_consent_required` на `lat/lon` + колонка `User.geo_consent` (миграция `c3d4e5f6a7b8`); `phone_pd` audit-only. **174 теста зелёные**, ruff/mypy чисто.
  - Legal: `pd-consent.md` + `privacy.md` Цели 1/5 → ст.6ч1п5; разделы 6.1/11.1 переписаны.
  - Mobile: `RootNavigator` пост-логин `ConsentGate`; `auth.consentRequired` (из `TokenOut` + `/users/me`); `ConsentScreen`→`ConsentGate` (сабмит в `/users/me/consent`, дизайн сохранён); `CodeScreen` без consent в verify. tsc/eslint 0.
- **Проверено curl:** `/users/me` отдаёт `consent_required`; `age18=false`→422; валид → `consent_required:false`.
- **Класс:** 🐞 баг (UX + юр-корректность).

## B-09 ✅ 🐞 — лента пустеет после одного свайпа (выбрал город → свайп → пусто)

- **Экран:** Лента «Рядом».
- **Проверено по логам/БД:** бэк `/items/feed` отдаёт **200 + 20 вещей** — бэкенд не при чём. Диагностика по логам Metro (`[DIAG-*]`): активная карточка свайпается (`indexChange 0→1`), но следующая визуально не появляется. Эмпирически (красная рамка на карточках): рендерится только активная, соседние невидимы.
- **Корневая причина:** `rn-swiper-list@3.0.0` (единственная версия под Reanimated 4, патчей нет) **некорректно показывает карточки стопки** в этом RN/Reanimated-окружении — `useAnimatedStyle` соседних карточек не выводит их на экран, хотя по коду должны (opacity 1). babel/worklets-конфиг и версии — корректны.
- **Решение (Option 2, обосновано — это ядро):** **выкинул `rn-swiper-list`, написал свой свайпер** на Reanimated 4 + gesture-handler (уже в стеке, 0 новых зависимостей). [SwipeDeck.tsx](../mobile/src/components/feed/SwipeDeck.tsx): одна draggable-карточка + следующая статично за ней, **обе одним компонентом с ключом по `item.id`** → при переходе «задняя → активная» React переиспользует инстанс (нет remount → нет перезагрузки `<Image>` → нет моргания). Drag/fling/spring-back, бейджи СОХРАНИТЬ/МИМО, кнопки ✕/✓, haptics, reduce-motion. Визуал/`SwipeCard` без изменений. tsc/eslint 0.
- **Промежуточная ошибка (зафиксирована):** сначала ошибочно диагностировал как stale-`activeIndex` и добавил `reloadKey`-ремаунт — не помогло (откатил); параллельно «моргание» при первом своём свайпере было из-за рендера следующей карточки **отдельным** элементом (remount картинки) — починено id-ключом.
- **Класс:** 🐞 баг (замена ядровой либы).
- **Гейты:** нет новых зависимостей → license-gate не нужен; визуал сохранён → impeccable не требуется. HARD RULE #2 `senior-frontend` применён.

## B-02 ✅ 🐞 — баланс баллов: показывать `0`, а не пустой бар (скрин 1)

**✅ Фикс:** [ProfileScreen.tsx](../mobile/src/screens/profile/ProfileScreen.tsx) — пока `available === null` (грузится) показываем `Skeleton` (translucent-white на тёмной карточке), затем число; `0` рендерится как «0», тире больше нет. Без флэша-0 (D-14: на points-поверхности нельзя мигать «0→300»). tsc/eslint 0.

- **Экран:** Профиль → карточка «Баллы активности».
- **Код:** [ProfileScreen.tsx:74](../mobile/src/screens/profile/ProfileScreen.tsx#L74) (`{available ?? '—'}`), стор [points.ts:8,14](../mobile/src/store/points.ts#L8) (`available: number | null`, init `null`).
- **Причина:** до загрузки `available === null` → рендерится `'—'`; в `font.display` 52px тире выглядит как белый брусок (то, что на скрине). Ноль (`0 ?? '—'` → `0`) отображается корректно, проблема именно в not-loaded-состоянии.
- **Решение:** показывать `0` для нуля/незагруженного (или skeleton-плейсхолдер вместо тире — на усмотрение impeccable). Источник баланса (`Σ PointsTransaction`) НЕ трогаем.
- **Класс:** 🐞 баг (косметика отображения, не экономика).
- **Гейты:** нет.

## B-03 ✅ 🎨 — карточка «Город»: кривое соотношение левой/правой стороны (скрин 2)

**✅ Фикс:** [ProfileScreen.tsx](../mobile/src/screens/profile/ProfileScreen.tsx) — info-блок `flex:1`, значение `numberOfLines={1}`, действие «Сменить» + рисованный chevron → читается как «tap to change», нет мёртвого зазора. tsc/eslint 0.

- **Экран:** Профиль → строка «Город / Сменить».
- **Код:** [ProfileScreen.tsx:85-91](../mobile/src/screens/profile/ProfileScreen.tsx#L85-L91) + стили [:164-177](../mobile/src/screens/profile/ProfileScreen.tsx#L164-L177) (`cityRow` = `space-between`).
- **Причина:** левый блок узкий, «Сменить» уезжает к правому краю с большим пустым зазором → визуальный дисбаланс.
- **Класс:** 🎨 визуал.
- **Гейты:** HARD RULE #3 `impeccable` (+ `mobile-design`).

## B-04 ✅ ✨ — полноценный профиль: рейтинг + аватар + описание

**✅ Реализовано (свой профиль). Гейты HARD RULE #1: `product-manager` (APPROVE) + `ux-researcher` (REVISE→учтено R-1..R-6) + `legal-advisor` (REVISE→17 требований выполнены). HARD RULE #3 impeccable-craft. HARD RULE #2 senior-backend/frontend.**

- **Решения гейтов:**
  - **Аватар = обычные ПД, НЕ биометрия** (ст.11): отдельного согласия не нужно (покрыт Целями 1/3, ст.6 ч.1 п.5); но **аватар не уходит в Gemini** → остаётся RF-резидентным, без trans-border, без нейромодерации (reactive-report). Зафиксировано **D-35**.
  - Аватар **опциональный**, дефолт = инициалы; nudge «можно не своё лицо»; виден только участникам сделки (female-safety, UX R-1).
  - Рейтинг: «**Надёжность** · X.X · N сделок»; при <3 сделок — «Новый участник · сделок пока мало» (D-13 floor, без голого числа, без звёзд).
  - bio ≤ 120, безопасный placeholder + клиентский soft-guard (телефоны/ссылки → warning, не блок).
  - **Скоуп этого прохода — свой профиль.** Показ аватара/bio получателя на accept-gate (`AcceptCard`) = fast-follow (PM-ценность воронки), **не сделан** в этом проходе.
- **Бэкенд:** колонка `User.bio` (миграция `e5f6a7b8c9d0`, String 160); `UserRead` +`bio` +`deals_done` (COMPLETED-счётчик, [rating_service.count_completed_deals](../backend/app/services/rating_service.py)) + **presign `avatar_url`**; `UserUpdate` partial (`model_fields_set`) + `name`/`bio`(max 120); `POST/DELETE /users/me/avatar` (EXIF-strip+ресайз 512 через `process_image`, RF-S3, `storage_key(ext,"avatars")`); `account_service` чистит bio + **физически удаляет S3-объект аватара** при удалении аккаунта (legal req 11/12). **188 тестов** (+8 `test_profile.py`), mypy/ruff чисто. Curl-проверено: avatar → presigned minio-URL, bio PATCH, delete → S3-purge.
- **Mobile:** [types/user.ts](../mobile/src/types/user.ts) +bio/+deals_done; [api/users.ts](../mobile/src/api/users.ts) `updateProfile`/`uploadAvatar`/`removeAvatar`; [store/profile.ts](../mobile/src/store/profile.ts) +name/avatar/bio/rating/dealsDone +`applyUser`; [ProfileScreen.tsx](../mobile/src/screens/profile/ProfileScreen.tsx) редизайн с зонами «видят участники сделки» / «только ты» (UX R-4); [AvatarPickerSheet](../mobile/src/components/profile/AvatarPickerSheet.tsx) (галерея/камера/удалить + nudge), [EditFieldSheet](../mobile/src/components/profile/EditFieldSheet.tsx) (имя/bio, счётчик, soft-guard); [Screen](../mobile/src/components/ui/Screen.tsx) без изменений. tsc strict 0 / eslint 0.
- **Legal:** обновлены privacy.md, pd-consent.md, tos.md (§5.5 ст.152.1 ГК), community-rules.md (§4.2/4.6) + **D-35**. `consent_version` не бампался (уточнение раскрытия в рамках целей).
- **Полиш по фидбеку владельца:**
  - **Круговой кроппер аватара:** `expo-image-picker` даёт только квадратную рамку (нет круглого оверлея). Написал свой [AvatarCropper](../mobile/src/components/profile/AvatarCropper.tsx) (Instagram/Telegram-стиль: круглое окно + затемнение annulus-border'ом без extra-deps, pan/zoom на Reanimated+gesture-handler, on-device crop→512 через `expo-image-manipulator`). Остаётся в Expo Go (без dev-client). Новая зависимость `expo-image-manipulator` — **`license-engineer` APPROVE** (MIT, on-device, без сети/trans-border, без новых разрешений; серверный EXIF-strip остаётся авторитетным).
  - **Зонирование privacy-лейблов:** «Видят участники сделки» / «Только ты» переделаны в единообразные заголовки над своей зоной, без рассинхрона выравнивания и негативных маржинов. Иконки — **Ionicons `eye-outline` / `eye-off-outline`** (рисованный View-«глаз» выходил «таблеткой»). Новая зависимость `@expo/vector-icons` — **`license-engineer` APPROVE** (MIT, on-device icon-font, без сети/ПД, Expo Go-совместимо). Carry-forward (не блокер альфы): добавить MIT-текст шрифта в notices-лист до публикации в сторах.
- **Класс:** ✨ фича (новый контракт + экран + ПД-расширение).

## B-05 ✅ ✨ — выбор состояния при загрузке + нейро-санитар (ядро; try-on отложен)

**✅ Реализовано (ядро). Эпик оказался из 3 частей; владелец зафиксировал скоуп: 4 уровня (без FOR_REPAIR), толерантный санитар, try-on фазируется отдельно. Гейты HARD RULE #1: `product-manager` + `business-analyst` (APPROVE+conditions) + `ux-researcher` (REVISE→учтено) + `license-engineer` (APPROVE 1 non-blocker). Зафиксировано D-02 (поправка) + D-36.**

- **Шкала 3→4:** `ItemCondition` += `LIKE_NEW`; D-02 фактор **27/20 (1.35)** — business-analyst проверил: на всех 7 base различимое целое, без коллизий. Лейблы: Новое / Почти новое / Хорошее / Поношенное.
- **Источник правды = user-declared, нейро = санитар (толерантный, owner-locked):** юзер выбирает состояние при загрузке (`Item.declared_condition`); нейро оценивает **независимо**; завышение на **≥2 ранга** (или NEW при нейро GOOD/FAIR) → цена по нейро (даунгрейд, вещь всё равно ACTIVE); 1-ранговое завышение и занижение — проходят как заявлено; ≥2 + низкая уверенность нейро → ручная очередь. `_resolve_effective_condition` + gap-логика в [moderation_service.py](../backend/app/services/moderation_service.py).
- **Нейропровайдер обогащён** ([moderation.py](../backend/app/services/moderation.py)): `GeminiModerationProvider` шлёт **все фото вещи (≤5)** за 1 вызов + structured `responseSchema` (состояние+conf, `defect_flags`, tryon-prep). declared в промпт НЕ передаётся (честный санитар). stub эхо-нит declared (dev цены не ломаются).
- **Дефект-ось** (`Item.defect_flags`, neuro-only): теги показываются получателю в карточке ([SwipeCard.tsx](../mobile/src/components/feed/SwipeCard.tsx)); цену не двигают. `condition_note` (≤80) — опц. заметка юзера.
- **Try-on (fashn.ai) — ОТЛОЖЕН** (свой legal+license гейт; фото тела = спец-категория). tryon-prep поля захвачены в `moderation_meta` для будущего.
- **Бэкенд:** миграция `f6a7b8c9d0e1` (LIKE_NEW enum + 3 колонки); `POST /items` принимает `declared_condition` (обяз.) + `condition_note`; `FeedItemRead`/`ItemRead`/`ModerationQueueItem` отдают defect_flags/note/declared. **196 тестов** (+8 B-05), mypy/ruff чисто. Legal: pd-consent §11.3 единичное «Только фото»→мн.ч. (license FLAG-1).
- **Mobile:** [UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx) — селектор состояния (4 ряда с always-visible описаниями, без дефолта, после фото — UX-1/UX-2) + опц. заметка; [itemText.ts](../mobile/src/lib/itemText.ts) лейблы/опции/дефект-метки; defect-теги в SwipeCard. tsc/eslint 0.
- **Класс:** ✨ фича, экономико-затрагивающая.

## B-06 ✅ 🎨 — кривые табы в «Избранном» (скрин 3)

**✅ Фикс:** [FavoritesScreen.tsx](../mobile/src/screens/favorites/FavoritesScreen.tsx) «Активные сделки» → «Сделки» (влезает в 1 строку) + [Segmented.tsx](../mobile/src/components/ui/Segmented.tsx) `numberOfLines={1}` (safety net). Пилюли ровные. tsc/eslint 0.

- **Экран:** Избранное → сегменты «Сохранённые · Активные сделки · Пропущенные».
- **Код:** [Segmented.tsx:32](../mobile/src/components/ui/Segmented.tsx#L32) (label без `numberOfLines`), стили [:40-52](../mobile/src/components/ui/Segmented.tsx#L40-L52); метки в [FavoritesScreen.tsx](../mobile/src/screens/favorites/FavoritesScreen.tsx).
- **Причина:** при 3 равных flex-сегментах средняя метка «Активные сделки» переносится на 2 строки → разная высота пилюль, «кривизна».
- **Решение:** `numberOfLines={1}` + выравнивание высоты (или короче метка, напр. «Сделки»); проработать через impeccable.
- **Класс:** 🎨 визуал.
- **Гейты:** HARD RULE #3 `impeccable` (+ `mobile-design`).

## B-10 ✅ 🐞 — онбординг показывается на каждом запуске (даже после «Дальше»/«Пропустить»)

**✅ Фикс (license-engineer approve):** флаг `seen` персистится в `AsyncStorage` ([onboarding.ts](../mobile/src/store/onboarding.ts)) + `hydrated`-гейт в [RootNavigator](../mobile/src/navigation/RootNavigator.tsx): онбординг показывается только `hydrated && !seen` → returning-юзер идёт сразу в Tabs без вспышки. Установлено через `expo install` (SDK-matched). tsc/eslint 0.

- **Экран:** Онбординг «Отдай, чтобы брать» (скрин 1).
- **Причина:** [onboarding.ts](../mobile/src/store/onboarding.ts) — флаг `seen` живёт **только в памяти**, слоя персистентности нет (комментарий в сторе это и фиксирует как alpha-trade-off). Любой холодный старт (в dev — каждый reload Metro; в prod — kill+relaunch) сбрасывает `seen` → онбординг снова.
- **Фикс:** персистить `seen` (per-install) в `expo-secure-store` или `AsyncStorage`. Тот же слой нужен для B-07 (refresh-токен) и онбординг-флага — стоит завести один раз.
- **Класс:** 🐞 баг.
- **Гейты:** новая зависимость (storage) → лёгкий `license-engineer`-чек. ПД во флаге нет.

## B-11 ✅ 🎨 — карточка в «Сохранённых»: ломаный лейаут, нужен редизайн (скрин 2)

**✅ Фикс:** [FavoriteCard.tsx](../mobile/src/components/favorites/FavoriteCard.tsx) редизайн — meta в одну строку с `numberOfLines={1}` (не наезжает на кнопку), фото 72, единственное действие «Хочу забрать» по центру, «Убрать» → ненавязчивый ✕ в углу (убран из колонки действия). tsc/eslint 0.

- **Экран:** Избранное → «Сохранённые» → [FavoriteCard.tsx](../mobile/src/components/favorites/FavoriteCard.tsx).
- **Наблюдение:** кнопка «Хочу забрать» наезжает на текст («поношенное»), «5 баллов · поношенное · твой город» тесно/обрезано, «Убрать» прижато. Композиция требует переработки.
- **Класс:** 🎨 визуал.
- **Гейты:** HARD RULE #3 `impeccable` (+ `mobile-design`).

## B-12 ✅ ✨ — объединить «Загрузить» и «Мои вещи» в один таб (скрин 3)

**✅ Реализовано (гейты HARD RULE #1: `product-manager` + `ux-researcher` — оба REVISE→учтено; HARD RULE #3 impeccable-craft).**

- **Гейт-вердикты (оба REVISE, сошлись):** FAB-в-углу под запретом — загрузка это ядровое действие петли «отдай → бери», от неё зависит **ликвидность** (главная метрика); прятать её на вторичном экране = риск конверсии cold-start. Требование обоих: загрузка остаётся постоянно видимой в таб-баре как **акцентный таб** (паттерн Depop/Vinted/Instagram, кросс-платформенно — FAB не нативен для iOS HIG). UX добавил R-1..R-5 (give-семантика цвета, «Отдать» как глагол, модалка с «Добавить ещё» для пакетной загрузки, empty-CTA → модалка, прогон через impeccable).
- **Развилка решена владельцем:** «лицо» объединённого таба = **«Отдать» (акцент-таб)**, не «Мои вещи». «Мои вещи» переезжают в Профиль.
- **Дизайн (impeccable-craft, в дизайн-системе):** таб-бар 5→**4**: Рядом · Избранное · **Отдать** · Профиль. «Отдать» = **обычный таб** (контент = экран загрузки; та же раскладка иконка+лейбл, что у соседей — `UploadIcon` rounded-square-«+»), постоянно покрашенный в брендовый **give-зелёный** (DESIGN.md: зелёный = «отдаю», оба тинта пер-скрин). Ведёт себя как соседние табы — мгновенно, без выезда/«Назад»/шторки.
- **Модель консистентности навигации (решение владельца):** 4 верхних раздела одинаковы (табы, без «Назад»); стрелка ‹-«Назад» — **только у drill-in** (Мои вещи из Профиля, чат сделки). Это конвенция при нижнем таб-баре (альтернатива «лента-хаб без таб-бара» отклонена).
  - **2 итерации по фидбеку:** (1) filled-зелёный бейдж 34px «плавал» выше соседних иконок → обычный окрашенный таб; (2) загрузка была push-экраном со стрелкой «Назад» (рассинхрон с табами) + модалкой-шторкой → стала **контентом таба** без хедер-навигации.
- **Навигация:**
  - [TabNavigator.tsx](../mobile/src/navigation/TabNavigator.tsx): таб `Give`, `component={UploadItemScreen}`, `tabBarActiveTintColor`/`InactiveTintColor` пер-скрин = `give`. `VALID_TABS`-гард на `EXPO_PUBLIC_DEV_TAB` (стейл `Upload`/`MyItems` больше не крашит навигатор). **Motion переключения табов** (impeccable): `animation:'shift'` (латеральный сдвиг + кроссфейд, направленный по порядку табов) на ease-out-expo (`transitionSpec` timing `dur.d2`/`easeOut`); `prefers-reduced-motion` → `'fade'` (`dur.d1`) через reanimated `useReducedMotion`.
  - [RootNavigator.tsx](../mobile/src/navigation/RootNavigator.tsx): из табов в root-стек переехал только `MyItems` (push, drill-in). `Upload` — это таб, не root-route.
  - [types.ts](../mobile/src/navigation/types.ts): `Tabs: NavigatorScreenParams<TabParamList>` (чтобы drill-in мог поп-нуть назад и выбрать таб); `Upload` убран из root-route.
  - [UploadItemScreen.tsx](../mobile/src/screens/upload/UploadItemScreen.tsx): контент таба, без хедер-навигации (как Профиль и пр.), title «Отдать вещь»; done-стейт = **«Добавить ещё вещь»** (primary, batch-momentum) + **«Мои вещи»** (`nav.navigate('MyItems')` + reset формы под спудом).
  - [MyItemsScreen.tsx](../mobile/src/screens/items/MyItemsScreen.tsx): drill-in из Профиля с ‹-назад; пустой CTA «Добавить вещь» → `nav.navigate('Tabs', { screen: 'Give' })` (поп назад + выбор таба «Отдать»).
  - [Screen.tsx](../mobile/src/components/ui/Screen.tsx): переиспользуемый хедер — опц. `onBack` (‹) для drill-in (`onClose` ✕ оставлен в API на будущее). Обратно-совместим.
  - [MyItemsScreen.tsx](../mobile/src/screens/items/MyItemsScreen.tsx): push-экран с ‹-назад (`Screen onBack`); empty-CTA → модалка `Upload`.
  - [ProfileScreen.tsx](../mobile/src/screens/profile/ProfileScreen.tsx): новый ряд «Мои вещи» (grid-иконка + счётчик через `getMyItems`, RU-плюрал, refresh на focus) → push `MyItems`.
  - [Screen.tsx](../mobile/src/components/ui/Screen.tsx): переиспользуемый header — опциональные `onBack` (‹) / `onClose` (✕), рисованные бордерами (без icon-font). Обратно-совместим (без пропсов — прежний title).
- **Бэкенд:** не затронут (чистая mobile-навигация, миграций нет). tsc strict 0 / eslint 0.
- **Класс:** ✨ фича (изменение навигации/IA).

---

### Сводка по гейтам

| #    | Класс    | Можно править сразу? | Гейты перед кодом                                  |
| ---- | -------- | -------------------- | -------------------------------------------------- |
| B-01 | 🐞 баг   | ✅ готово            | —                                                  |
| B-02 | 🐞 баг   | ✅ готово            | —                                                  |
| B-03 | 🎨 визуал| ✅ готово            | `impeccable`                                       |
| B-04 | ✨ фича  | ✅ готово            | PM + ux-researcher + legal (D-35) + impeccable     |
| B-05 | ✨ фича  | ✅ ядро готово       | PM + business-analyst + ux + license (D-02/D-36)   |
| B-06 | 🎨 визуал| ✅ готово            | `impeccable`                                       |
| B-07 | 🐞 баг   | ✅ готово            | лёгкий `security-reviewer` (хранение refresh)      |
| B-08 | 🐞 баг   | ✅ готово            | legal-advisor + business-analyst (пройдены)        |
| B-09 | 🐞 баг   | ✅ готово            | —                                                  |
| B-10 | 🐞 баг   | ✅ готово            | лёгкий `license-engineer` (storage-dep)            |
| B-11 | 🎨 визуал| ✅ готово            | `impeccable`                                       |
| B-12 | ✨ фича  | ✅ готово                  | `ux-researcher` + `impeccable`                     |
