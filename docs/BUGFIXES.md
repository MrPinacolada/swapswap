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

## B-13 🔧 ✨ — виртуальная примерка (try-on, fashn.ai) + редизайн карточки «Сохранённых» в шторку-деталь

> **Owner-директива «делаем все» (2026-06-28):** try-on **разморожен** (был отложен в B-05/D-36); **оба** зарубежных AI (Gemini-модерация + fashn-примерка) **включены на альфе**; legal/152-ФЗ **полностью на владельце**; риск R-08/R-09 принят (РКН < ~1000 юзеров). Зафиксировано **[D-37](DECISIONS.md)**.

**Скоуп (одна фича, два узла):**
1. **Редизайн «Сохранённых» (B-11 продолжение):** тап по карточке открывает **шторку-деталь** (bottom-sheet) — большое фото, инфо, действия «Хочу забрать» / «Убрать» (нормального размера, чинит непопадаемый ✕ из B-11) + вход **«Примерить»**. Гейт HARD RULE #3 `impeccable` (+ `mobile-design`).
2. **Try-on:** захват фото тела (Цель 5 согласия, first-run) → `POST /tryon` → fashn image-to-image → результат в шторке.

**Условия (строятся независимо от risk-appetite — см. D-37):**
- **Цель 5 согласия** — body-photo = чувствительная категория ПД, отдельная trans-border цель (НЕ piggyback на Цель 4). Захват **point-of-use** (`User.tryon_consent` + `POST /users/me/tryon-consent` при первом «Примерить») — специфичное информированное согласие; текст Политики дополняется Целью 5; глобальный version-bump отложен.
- **Storage-first в РФ** (ст.18 ч.5): body-photo → Timeweb-S3 (РФ) до вызова fashn, EXIF-strip.
- **`FashnTryOnProvider`** за `TryOnProvider`-интерфейсом: kill-switch `tryon_provider` (`disabled`|`fashn`), no-train, delete-after-fetch, cost-guard (cap/user/day, ~$0.075/успешный вызов).

**Owner-actions (НЕ код, параллельно, приняты как открытые на альфе):** R-08 DPA с fashn.ai + Google CDPA (Vertex); R-09 РКН ст.22-amendment до ~1000 юзеров; re-acceptance body-photo trans-border.

- **Гейты:** HARD RULE #1 — `product-manager`+`ux-researcher` (размещение, D-36-сессия ✅) + `legal-advisor`+`license-engineer` (data/provider, D-36-сессия ✅, условия → owner-actions). HARD RULE #3 `impeccable` (шторка-деталь). HARD RULE #2 `senior-frontend`/`senior-backend`.
- **Класс:** ✨ фича (новый зарубежный SaaS + чувствительные ПД + редизайн UI).

## B-14 ✅ ✨ — навигация по нескольким фото в карточке (Tinder-стиль) + icon-кнопки экшена

**✅ Реализовано (owner-директива «делаем как у тиндера»). Гейт HARD RULE #1 `ux-researcher` — APPROVE с R-1..R-8 (конкретный спек). HARD RULE #3 impeccable-craft. HARD RULE #2 `senior-frontend`.**

- **Проблема:** вещь имеет до 5 фото, но карточка ленты показывала только `photo[0]`; в шторке «Сохранённых» был горизонтальный swipe-пейджер, конфликтующий со свайпом шторки.
- **Паттерн (Tinder, владелец принёс):** навигация по фото = **тап-зоны** (левая половина → пред., правая → след., без циклирования), горизонтальный свайп остаётся ТОЛЬКО под решение «беру/мимо» (тап ≠ свайп). **Сегмент-индикатор** сверху (по полоске на фото, активная — заполнена).
- **Лента** ([SwipeDeck.tsx](../mobile/src/components/feed/SwipeDeck.tsx)): тап-нав через `Gesture.Tap`, скомпонованный с pan через `Gesture.Race` (RNGH-нативно, без RN-Responder-конфликта); `photoIndex`-стейт в Card, render `photos[photoIndex]`. [SwipeCard.tsx](../mobile/src/components/feed/SwipeCard.tsx) — [SegmentBar](../mobile/src/components/feed/SegmentBar.tsx) + one-time fade-хинт (chevrons, раз на cold-start, R-7).
- **Шторка «Сохранённых»** ([FavoriteDetailSheet.tsx](../mobile/src/components/favorites/FavoriteDetailSheet.tsx)): FlatList-пейджер+точки → тот же тап-зоны (Pressable) + SegmentBar. Бонус: убран axis-конфликт горизонтального свайпа со шторкой. Слайд примерки остаётся первым.
- **Кнопки экшена → Ionicons** (R-5, либа уже в проекте): **Skip** `close` (62) · **Undo** `arrow-undo` (52, secondary) · **Take** `heart` белый (68, accent). Гейт предлагал `bookmark` (избегая дейтинг-коннотации), но **owner-override на белое сердце** — оно совпадает с иконкой таба «Избранное» (take = в избранное), консистентно. Текст-хинт «смахни или нажми» убран. Рисованные View-глифы выпилены.
- **Undo** (R-6): кнопка возвращает курсор на 1 (карточка переремаунтится по центру для пере-решения) + `onUndo` в [FeedScreen](../mobile/src/screens/feed/FeedScreen.tsx) реверсит серверный эффект (take → `removeFavorite`, skip → `reclaimMissed`); disabled когда нечего отменять.
- **Edge-cases:** 1 фото → нет сегментов/тап-зон/хинта (R-4); последнее/первое фото → тап без wrap (no-op). a11y-лейблы на зонах + кнопках (R-8). tsc strict 0 / eslint 0.
- **Перф (тиндер-моментальность):** (1) бэкенд-фид [items.py](../backend/app/api/items.py) теперь отдаёт **ВСЕ фото** вещи (а не `[0]`) — иначе сегментов/тап-нав не было; (2) **`expo-image`** (memory+disk-кэш переживает релонч, быстрый нативный декод, recycling, fade) через обёртку [Img](../mobile/src/components/ui/Img.tsx) на фид/saved/профиль/сделки; (3) **prefetch** ([SwipeDeck](../mobile/src/components/feed/SwipeDeck.tsx) + шторка): грею все фото текущей+следующей карточки + первое фото следующих 3 → свайп вперёд и тап по фото почти моментальны. Expo Go — перебилд не нужен. blurhash-плейсхолдер — Phase 2 (нужен бэкенд-препроцессинг; даёт мало поверх prefetch).
- **Класс:** ✨ фича (изменение ядрового UX-узла «лента свайпов»).

## B-15 ✅ 🐞 — «Unsupported FormDataPart implementation» при загрузке фото (аватар + вещь + примерка)

**✅ Фикс. HARD RULE #2 `senior-frontend`. Гейтов нет (транспортный багфикс, контракт не меняется).**

- **Корень (диагностировано по node_modules):** Expo SDK 56 ставит **глобальный WinterCG-`fetch`** (`expo/src/winter/fetch/convertFormData.ts`) — он web-стандартный и **НЕ умеет RN-овские `{uri,name,type}`-файловые части** (в их коде прямо: «`uri` is not supported for React Native's FormData») → бросает «Unsupported FormDataPart implementation». Все аплоады шли через `apiForm`→`fetch`, поэтому падали **все** (аватар, загрузка вещи, try-on).
- **Фикс:** [client.ts](../mobile/src/api/client.ts) `apiForm` переведён с `fetch` на нативный **`XMLHttpRequest`** — RN НЕ оверрайдит XHR (только `fetch`), и его `send(formData)` корректно шлёт `{uri,name,type}` через RCTNetworking. Сохранён `{uri,name,type}`-шейп (а не сырой Blob) — иначе FastAPI не распознал бы часть как файл (нужен filename). 401→refresh-retry + envelope-обработка сохранены.
- **Заодно** ([UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx)): фото вещи теперь нормализуется через `ImageManipulator` → чистый JPEG `file://` (как аватар) — чинит **HEIC с айфона** (Pillow на бэке его не декодит) + гарантирует реальную файловую часть.
- Новых нативных зависимостей нет → **перебилд dev-клиента не нужен**, Metro подхватывает. tsc strict 0 / eslint 0.
- **Класс:** 🐞 баг (транспорт аплоада под Expo-winter-fetch).

## B-16 ✅ 🐞 — краш «Мои вещи» + «Хочу забрать» уходило в никуда (заявку не видно/не принять)

**✅ Фикс. HARD RULE #2 `senior-backend`/`senior-frontend`. Гейт не нужен — дореализация заявленного D-18-флоу + контракт-фикс (по аналогии с B-07).**

- **Краш `Мои вещи`** ([itemText.ts](../mobile/src/lib/itemText.ts) `statusChip`): мобильный тип `ItemStatus` **не содержал `PENDING_ACCEPTANCE`** (бэк присваивает его при «Хочу забрать», D-18) → `statusChip` проваливался мимо всех `case` → `undefined` → `chip.label` падал. Добавил статус в [types/item.ts](../mobile/src/types/item.ts) + кейс «Хотят забрать» + **защитный `default`** (дрейф статусов больше не роняет карточку).
- **Заявка уходила в никуда:** по БД заявка реально создавалась (`Deal REQUESTED`, `Item PENDING_ACCEPTANCE`, favorite списан), но (1) не было тоста у получателя, (2) `REQUESTED` не входил в active-фильтр сделок, (3) хозяин видел заявку **только через live-WS** (`AcceptCard`), а на логине входящие не подгружались → оффлайн-хозяин её не видел (push отложен, D-10).
  - **Тост** на «Хочу забрать» ([FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx)): «Заявка отправлена. Когда хозяин подтвердит — появится сделка с чатом».
  - **A — хозяин подгружает входящие на (ре)коннекте:** новый `GET /deals/incoming` ([deals.py](../backend/app/api/deals.py) + `list_incoming_requests`) → `getIncomingRequests()` в [useRealtime](../mobile/src/ws/useRealtime.ts) на каждом connect → `onRequested` → `AcceptCard` всплывает (даже если заявка пришла, пока хозяин был оффлайн). Тап по «Хотят забрать»-строке пере-открывает `AcceptCard`.
  - **B — `REQUESTED` виден в «Сделках»:** добавил `REQUESTED` в `_ACTIVE_STATUSES` ([deal_service.py](../backend/app/services/deal_service.py)); [DealRow](../mobile/src/components/deals/DealRow.tsx) рисует role-aware: получатель «Ждём ответа хозяина» (без чата — он откроется на AGREED), хозяин «Хотят забрать».
- **Dev:** `SMS_MAX_REQUESTS_PER_DAY=100` в dev-env бэка (прод-дефолт `3` не тронут); счётчик `sms:*` в Valkey очищен.
- Проверено вживую: `/deals/incoming` отдаёт заявку хозяину, `REQUESTED` виден получателю в active. Бэк: ruff/mypy 0, **51 deal/items-тест зелёный**. Мобила: tsc/eslint 0.
- **Класс:** 🐞 баг (контракт-дрейф `ItemStatus` + незавершённая петля заявки).

## B-17 ✅ ✨ — «Хочу забрать» уходило без проверки баллов → теперь «баллы как тормоз» на самой заявке

**✅ Реализовано. Гейт HARD RULE #1 (экономика): `product-manager` (APPROVE: Option A + accept-backstop) + `business-analyst` (APPROVE с FR). HARD RULE #2 `senior-backend`.**

- **Было (по спеке §5.3 после D-18):** баланс проверялся ТОЛЬКО на accept (хозяин жмёт «Принять» → 422 `receiver_insufficient` если у получателя не хватает). Заявку можно было создать без баллов.
- **Проблема (PM):** single-slot — нищий получатель занимает единственный слот вещи; хозяин верифицирует, жмёт «Принять» → 422 → вещь зря погуляла из ленты. Бьёт по главной метрике (ликвидность 72ч) + непрозрачно для получателя. Восстанавливаем исходную §5.3.1 «нет баллов → нет заявки».
- **Реализация (BA-FR):** в [deal_service.py](../backend/app/services/deal_service.py) `request()` добавлена read-only проверка `get_balance(receiver) ≥ item.price_points` — после `already_requested`-проверки, до `Deal(...)`. **БЕЗ advisory-lock** (snapshot; лок на request при незафиксированном порядке = риск deadlock). Переиспользован `InsufficientPoints` → 422 `insufficient_points` «Нужно N баллов, у тебя M». Read-only → инвариант №1 не затронут.
- **Accept-backstop СОХРАНЁН** (два независимых guard): между request и accept получатель мог параллельно запросить другую вещь и уронить баланс → accept-проверка под advisory-lock остаётся жёсткой финансовой гарантией. Регресс-тест `test_accept_backstop_independent_of_request_check` фиксирует это намерение.
- **Мобила:** изменений не нужно — [FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx) `onRequest` уже ловит 422 и показывает `e.message` тостом, вещь остаётся в «Сохранённых». (Опц. follow-up — проактивно дизейблить «Хочу забрать» с подсказкой, HARD RULE #3 `impeccable`.)
- **Тесты:** +4 в [test_deal_flow.py](../backend/tests/test_deal_flow.py) (insufficient/zero/exact-balance на request + backstop) + дофинансированы 5 существующих request-тестов (раньше не давали баллов). **207 тестов зелёные**, ruff/mypy 0.
- **Класс:** ✨ фича (изменение экономики — где тормозят по балансу).

---

## B-18 ✅ ✨ — шторка «Хотят забрать» незакрываемая + не видно профиля + тапы по «Сделкам» мертвы

**✅ Реализовано. Гейт HARD RULE #1 (UX-узел «выбор получателя»): `ux-researcher` (APPROVE + 3 must-have). HARD RULE #3 `impeccable` (применён инлайн). HARD RULE #2 `senior-backend`/`senior-frontend`.**

- **Симптом (владелец):** (1) accept-шторка отдающего жёсткий трап — закрыть нельзя, только «Принять»/«Отклонить»; (2) в ней не виден профиль забирающего; (3) тапы по строкам списка «Сделки» ничего не делают.
- **Симптомы №1/№3 (трап + мёртвые тапы) — одно решение:** [AcceptCard](../mobile/src/components/deals/AcceptCard.tsx) был hard-gate (`enablePanDownToClose={false}` + backdrop `pressBehavior="none"`). Тот же backdrop рисуется поверх всего экрана «Сделки» → **перехватывал тапы по списку под собой**. Сделали закрываемой (свайп вниз + `pressBehavior="close"`) → трап снят, тапы по списку освобождены.
- **Симптом №2 («не открывается / профиль не вижу») — ИСТИННЫЙ корень (не sizing):** шторка управлялась из store через `useEffect`→`setTimeout`→`present()`. На этом стеке (RN New Arch + reanimated + gorhom 5.2.14) **`present()`, вызванный вне gesture-фрейма (из эффекта/таймера), дропается** — модалка не открывается вообще (ни backdrop). Сначала грешил на `enableDynamicSizing` (race высоты) — снёс в пользу фикс-`snapPoints`, НЕ помогло. Диагностировал инструментацией: fire-and-forget `GET /__dbg/<tag>` пинги в access-лог uvicorn (читаемый) на tap→open→present показали, что `present()` зовётся, но шторки нет. **Фикс:** показ императивно из обработчика тапа (как рабочая `FavoriteDetailSheet`) — AcceptCard → `forwardRef` с `open(req)`, смонтирован в [FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx), `present()` зовётся синхронно в gesture-фрейме row-тапа. Store [deals.ts](../mobile/src/store/deals.ts) упрощён (убраны `presentSeq`/`forcePresent`, остался `pending`/`reconcile`/`dismiss` для бейджа).
- **UX-вердикт (ux-researcher, APPROVE):** safety-gate — это сам accept (хозяйка видит профиль перед HOLD и встречей), а не принудительный немедленный ответ. Закрываемая шторка для женской аудитории = доверие. **3 must-have** против «забытой заявки» без пушей (D-10): бейдж «N» на «Сделки», таймер «осталось ~Xч» в строке и шторке, рейтинг по D-13 «★ x.x (N сделок)».
- **Re-entry / страховки:** заявка остаётся строкой «Хотят забрать» в «Сделках», тап → `acceptRef.open()`. [DealRow](../mobile/src/components/deals/DealRow.tsx) — субтайтл «осталось ~Xч»; [Segmented](../mobile/src/components/ui/Segmented.tsx) — опц. `badge` = `pending.length`; [lib/deal.ts](../mobile/src/lib/deal.ts) `requestCountdownLabel` (зеркалит `deal_request_timeout_hours=6`), [format.ts](../mobile/src/lib/format.ts) `dealsLabel`. Профиль — реальный аватар (если есть) + «★ x.x · N сделок / пока без сделок».
- **⚠️ Паттерн на будущее (важно):** в этом стеке `BottomSheetModal.present()` НАДЁЖНО работает только из обработчика жеста (onPress), а НЕ из `useEffect`/таймера/WS-колбэка. Авто-показ шторок по событию — императивно через ref из ближайшего пользовательского действия. То же касается [PushPrePrompt](../mobile/src/components/push/PushPrePrompt.tsx) (latent: presents из эффекта на смену таба — вероятно тоже не всплывает; чинить тем же приёмом при необходимости).
- **Бэкенд (контракт-правки, источник правды):** `DealRead +created_at` (для таймера в строке), `IncomingRequester +deal_count` (D-13), `IncomingRequestRead +created_at`; WS-событие `deal:requested` дополнено `created_at` + `requester.deal_count` + presign аватара → **паритет** live-WS и `/deals/incoming`-refetch. `created_at` берётся через `session.refresh` (server_default expired после flush, async не lazy-load'ит).
- **Тесты:** +2 в [test_deal_flow.py](../backend/tests/test_deal_flow.py) (countdown+trust на `/deals/incoming`, `created_at` на `/deals`). **209 зелёные**, ruff/mypy 0; mobile tsc/eslint 0.
- **Класс:** ✨ фича (поведенческое изменение UX-узла + контракт). См. D-39.

---

## B-19 ✅ ✨ — в сделке не виден человек (ни профиля, ни репутации) у обеих сторон

**✅ Реализовано. Гейт HARD RULE #1 (новая фича/эндпоинт + раскрытие ПД): `product-manager` + `business-analyst` + `ux-researcher` + `legal-advisor` — все APPROVE. HARD RULE #3 `impeccable` (инлайн). HARD RULE #2 `senior-backend`/`senior-frontend`.**

- **Симптом (владелец):** «я не вижу человека которому отдаю, так же как забирающая не видит меня — ни профиля, ни отзывов». Шапка экрана сделки/чата показывала только вещь. `Deal` не нёс данных об участниках; публичного профиля чужого юзера не было вообще.
- **Scope (подтверждён владельцем):** «Профиль + репутация». Текстовых отзывов в системе нет и не делаем — репутация = рейтинг надёжности ★ (D-13) + число завершённых сделок.
- **Свод гейтов (конфликты разведены):** механизм — отдельный `GET /deals/{id}/partner` (ux) вместо встраивания в DealRead (PM/BA) → чище: нет «counterparty=None» на action-ответах, строгая whitelist-схема (legal). **bio НЕ показываем** (3:1, legal-минимизация). Cold-start <3 сделок → «Новый участник» без числа (ux, чтобы не клеймить). Статусы — `AGREED/GIVER_CONFIRMED/DISPUTED/COMPLETED`; `CANCELLED/REQUESTED` → 404 (legal закрывает после отмены + BA-история на COMPLETED). SMS-✓-бейдж (PM) пропущен — 100% юзеров verified, не различает.
- **Бэкенд:** строгая `CounterpartyProfile {id, name, avatar_url, rating, deal_count, is_deleted}` (whitelist, НЕ «User минус телефон» — legal must-have); [deal_service.get_partner](../backend/app/services/deal_service.py) (участник + status-gate + soft-delete masking, D-33); [GET /deals/{id}/partner](../backend/app/api/deals.py) (presign аватара). Counterparty вычисляется относительно вызывающего (giver↔receiver). Анти-энумерация: отдельного публичного `/users/{id}` нет.
- **Мобила:** [DealChatScreen](../mobile/src/screens/deal/DealChatScreen.tsx) — two-band шапка (личность сверху: аватар+имя+репутация, тап → [PartnerSheet](../mobile/src/components/deals/PartnerSheet.tsx); вещь+статус снизу как контекст). Профиль тянется на mount параллельно чату; 404 → без identity-band. PartnerSheet — императивный показ через ref (урок B-18). Cold-start едино через `trustLine` ([format.ts](../mobile/src/lib/format.ts)): <3 сделок → «Новый участник», иначе «★ x.x · N сделок»; применён и в AcceptCard. runAction мёржит display-поля, чтобы шапка не пустела после «Я отдала».
- **Legal (must-have доки):** `deal_count` + контекст раскрытия (активная/завершённая сделка, без bio, не после отмены) в [privacy.md](../backend/app/legal/privacy.md) (3.3, 7.2) и [pd-consent.md](../backend/app/legal/pd-consent.md) (Цель 1, 5.2). Owner-action (не блокер): подсказка под полем «имя» «видно участникам сделок», реквизиты оператора в доках.
- **Тесты:** +5 в [test_deal_flow.py](../backend/tests/test_deal_flow.py) (видимость обеими сторонами на AGREED, 404 не-участнику, 404 на REQUESTED, 404 после CANCELLED, masking soft-deleted). **214 зелёные**, ruff/mypy 0; mobile tsc/eslint 0.
- **Класс:** ✨ фича (новый эндпоинт + раскрытие ПД). См. D-40.

---

## B-20 ✅ 🎨 — редизайн чата сделки (кривая шапка с двумя кружками + футер жрёт пол-экрана)

**✅ Реализовано. HARD RULE #3 `impeccable` (инлайн).**

- **Симптом (владелец, скрин):** шапка [DealChatScreen](../mobile/src/screens/deal/DealChatScreen.tsx) с two-band выглядела «кривой» — аватар (круг) и фото вещи (кружок) стопкой у левого края + статус-чип вразнобой; футер (DealActionBar + инпут) съедал ~пол-чата.
- **Шапка:** two-band → **одна чистая identity-строка** (back · аватар · имя+репутация · статус-чип), а вещь вынесена в **отдельную slim-полосу-контекст** под шапкой (rounded-**rect** thumb в sunk-band) — круглый аватар и прямоугольный thumb больше не читаются как «два кривых кружка».
- **Футер:** [DealActionBar](../mobile/src/components/deals/DealActionBar.tsx) — вторичные ссылки «Отменить сделку» / «Есть проблема» в **одну строку** (были стопкой) + ужаты паддинги → перестал жрать вертикаль. Первичная кнопка не тронута (иерархия по UX-гейту сохранена).
- **Класс:** 🎨 визуал (полировка экрана, поведение не менялось).

## B-21 ✅ 🎨 — форма загрузки: два инпута без ролей (скрин)

**✅ Реализовано. HARD RULE #3 `impeccable` (инлайн).**

- **Симптом (владелец):** в [UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx) два инпута рядом, разные по дизайну, непонятно кто есть кто. По факту: заметка о состоянии (сабфилд «Состояние») + «Название» вещи **без лейбла** → читался как второй мистический филд.
- **Фикс:** заметка привязана к «Состояние» (плейсхолдер «Добавить заметку о состоянии (необязательно)»), «Название» получил **свой лейбл-секцию**, оба инпута приведены к **одному стилю** → роли явные, поля разнесены.
- **Класс:** 🎨 визуал.

## B-22 ✅ ✨ — мало типов вещей (категорий-шмоток)

**✅ Реализовано. Гейт HARD RULE #1 (экономика, категория→баллы D-02): `product-manager` + `business-analyst` — оба APPROVE. См. D-41.**

- **Симптом (владелец):** «категорий не хватает» — уточнил: **типы шмоток** (не «Состояние», не «быт»). Было 7 гардеробных типов.
- **Гейт:** PM — wardrobe-only +4, «быт» осознанно отложен (ликвидность 72ч, модерация, cold-start). BA — pure catalogue extension (не D-02 scope-amendment), сид через `CATEGORY_SEED` (не Alembic), `key` уникален, idempotent upsert; **обязательно синк `_TAXONOMY`** в модерации.
- **+4 типа** ([category_service.py](../backend/app/services/category_service.py)): Спортивная одежда (6), Бельё и ночная одежда (3), Купальники и пляжная одежда (6), Аксессуары для праздников (6). **FORMAL_ACCESSORIES = 6, а не 5** (PM предлагал 5, но 5 ломает ×3-сетку — BA флаг) — на грид, cold-start-постура как у SPORTSWEAR/SWIMWEAR.
- **Реализация:** +4 в `CATEGORY_SEED`; soft-гард `base_price_points % 3 == 0` (raise, не assert — ruff S101); `_TAXONOMY` в [moderation.py](../backend/app/services/moderation.py) синхронизирован (иначе новые типы отсеются как «не одежда»); ре-сид dev (11 категорий). Мобила без изменений — тянет `GET /categories` динамически. **214 тестов зелёные**, ruff/mypy 0.
- **⚠️ «Быт» — открытый вопрос владельца:** позиционирование включает «быт», но household ломает главную метрику (PM). Если нужен — это амендмент D-02 (product-manager gate + переписать WRONG_CATEGORY-копию + Gemini-промпт). Отложено, ждёт решения владельца.
- **Класс:** ✨ фича (расширение каталога, экономика).

---

## B-23 ✅ ✨ — спрятать системный нав-бар (immersive)

**✅ Реализовано (Android). HARD RULE #3 `mobile-design` (инлайн).**

- **Запрос (владелец):** прятать стандартный телефонный нав-бар, если можно.
- **Платформенная правда:** **Android — да** (приложение Android-first, APK), **iOS — нельзя** (Apple не даёт убрать home-indicator; макс. авто-затемнение, возвращается при касании) → на iOS осознанный no-op.
- **Итоговая реализация (пересмотр).** Сначала пробовали runtime-хук `useHideNavigationBar` (`expo-navigation-bar.setVisibilityAsync`) в App.tsx — в **Expo Go** бар прятался, но оставлял **белую полосу** у нижнего края: Expo Go не включает edge-to-edge (это build-time натив), заполнить освобождённую зону нечем. Откатили хук, `immersive.ts` удалён. **Финал:** config-plugin `["expo-navigation-bar", { "hidden": true }]` в [app.json](../mobile/app.json) — прячет бар нативно через app-theme стиль. Применяется **только в реальном билде** (Expo Go игнорирует кастомную тему → dev-режим чистый, полосы нет). Edge-to-edge в SDK 56 **обязателен** (Android 16 форсит, `edgeToEdgeEnabled` больше не настраивается) → освобождённую зону рисует само приложение, полосы нет. iOS — no-op (Apple не даёт убрать home-indicator).
- **Проверка:** tsc/eslint 0; `expo config` резолвит плагин. **Эффект виден только в EAS-сборке (см. B-25), НЕ в Expo Go** — это by design. iOS без изменений.
- **Класс:** ✨ фича (платформенный chrome).

---

## B-24 ✅ ✨ — фильтры ленты по типу вещи и новизне

**✅ Реализовано. Гейт HARD RULE #1 (лента свайпов + новые параметры контракта): `product-manager` + `business-analyst` + `ux-researcher` — все APPROVE. HARD RULE #3 `impeccable`/`mobile-design` (инлайн). См. D-42.**

- **Запрос (владелец):** на экран «Рядом» — фильтры по типу вещи (категория) и по её новизне (состояние), «в один row со словом Рядом».
- **Гейты (конфликты разведены):** BA — свайп-вправо zero-cost (D-18) → это discovery-фича, НЕ экономика; контракт **multi-select** (`category_ids`/`conditions`, repeated query-params, additive AND, cursor-reset обязателен, невалидный enum→422, unknown category→пусто, индекс отложен). ux — **триггер-иконка в строке + шторка** (НЕ инлайн-пилюли/лента чипов: свайп-лента = поток, не каталог), **single-select** в UI, плашка активного фильтра + дружелюбный empty-state. PM — approve + timing-caveat (на альфе малый пул → чаще пусто; советовал бету/флаг, владелец просит сейчас → строим + empty-state-страховка).
- **Бэкенд:** [GET /items/feed](../backend/app/api/items.py) += опц. `category_ids: list[int]` + `conditions: list[ItemCondition]` (additive AND к гео/статус/owner/skip). +6 тестов ([test_items_api.py](../backend/tests/test_items_api.py): category/condition/multi/invalid-422/unknown-empty/**гео-инвариант не обходится фильтром**). **220 зелёных**, ruff/mypy 0.
- **Мобила:** [getFeed](../mobile/src/api/items.ts) opts+repeated-params (single-select UI шлёт список из 1); [Screen](../mobile/src/components/ui/Screen.tsx) += `headerRight`-слот; новый [FeedFilterSheet](../mobile/src/components/feed/FeedFilterSheet.tsx) (паттерн PartnerSheet, императивный present B-18, чипы «Что ищешь?»+«Состояние»+«Показать вещи»/«Сбросить»); [FeedScreen](../mobile/src/screens/feed/FeedScreen.tsx) — триггер-иконка `options-outline` с бейджем, плашка «Платья · Новое ✕» (тап=сброс), фильтр-aware empty-state, cursor-reset через `load()`. tsc/eslint 0.
- **Класс:** ✨ фича (discovery/UX; не экономика). См. D-42.

---

## B-25 ✅ 🔧 — EAS Android build (раздача APK с лендинга)

**✅ Пайплайн настроен. Инфра/DevOps (`senior-devops`, инлайн) — не фича/экономика/ПД → HARD RULE #1 не триггерится. Уведомление `license-engineer`: добавлен `expo-build-properties` (first-party Expo, MIT, build-time, без runtime/данных/trans-border).**

- **Контекст:** модель раздачи SWAP — APK с лендинга (Android-first). iOS вне MVP-альфы: у iOS нет сайдлоада, «скачать с сайта» = либо enterprise-cert (серый, отзыв Apple), либо PWA (др. продукт), либо TestFlight ($99 Apple + ревью). Первый шаг — рабочий Android-билд.
- **Профили ([eas.json](../mobile/eas.json)):** `preview` (internal APK, для лендинга — прод-URL позже) / `production` (app-bundle) уже были; добавлен **`local`** (`extends: preview`, `credentialsSource: local`, `env.EXPO_PUBLIC_API_URL=http://<LAN-IP>:8000`) — тестовый APK на свой телефон против локального бэка.
- **Backend URL:** standalone-APK не умеет `localhost`; `.env` в EAS не попадает (gitignore + git-архив) → адрес вшит в `local.env`, НЕ в `.env`.
- **Cleartext (SECURITY, `senior-security` инлайн):** `["expo-build-properties", { android: { usesCleartextTraffic: true } }]` в [app.json](../mobile/app.json) — иначе release-APK блокирует `http://` к LAN-бэку. ⚠️ **Убрать или заscope'ить под LAN-IP (networkSecurityConfig) перед prod/landing-APK** (там HTTPS). Трекается здесь + в `app.json extra._buildNotes`.
- **Nav-bar:** см. B-23 — `expo-navigation-bar { hidden: true }` даёт чистый скрытый бар именно в билде.
- **Keystore:** EAS не генерит keystore в `--non-interactive` → сгенерён локальный (`keytool`, `mobile/credentials/swap-local.keystore` + `credentials.json`, оба **gitignored**). ⚠️ **Бэкапить** (потеря = не обновить этот APK-трек). Прод-ключ позже — EAS-managed (RF-req #3).
- **Проект:** `@vasiasko112/swap` (`eas init --force`), `extra.eas.projectId` в app.json.
- **Запуск (owner-prereq):** LAN-бэк на `0.0.0.0:8000` + `SMS_DEV_MODE=true` (dev-код виден в release-APK — приходит из ответа бэка `dev_code`, не гейтится мобильным `__DEV__`). Авто-логин `EXPO_PUBLIC_DEV_TOKEN` в release выключен → вход по телефону+SMS.
- **OTA:** `expo-updates` не установлен → APK крутит вшитый JS. Для landing-обновлений позже: `expo-updates` + EAS Update / self-hosted OTA (D-16/D-30) + баннер «новая версия APK» (D-10).
- **Класс:** 🔧 инфра/DevOps.

---

## B-26 ✅ 🎨 — hero лендинга: WebGL-поле → бесконечная лента крупных карточек

**✅ Реализовано. Гейт HARD RULE #1 `voltagent-biz:ux-researcher` — APPROVE with binding revisions. HARD RULE #3 `impeccable` + HARD RULE #2 `senior-frontend` (инлайн).**

- **Запрос (владелец):** заменить hero-анимацию — вместо WebGL-силуэтов сделать **бесконечную ленту крупных карточек справа→налево**, **края размыты через прозрачность**, время от времени **лента останавливается → центральная карточка чуть увеличивается → возвращается → лента продолжает**.
- **UX-гейт (binding revisions):** композиция **(B)-адаптированная** — вордмарк+копи+CTA доминанта (z2), лента амбиентный **правый бэнд** (десктоп) / короткая полоса **под CTA** (мобайл), не перекрывая кнопку; **реальные фото** (не эмодзи) + points-pill + подпись `title · geo · dist`; отдельный лёгкий компонент (не переиспользовать SwipeCard); пороги: loop 38-45s, zoom ≤1.10×, pulse 8-14s рандом, одна карточка, ease-out (no bounce), reduced-motion → статика, cross-fade фото 200ms; CSS/DOM (не WebGL).
- **2 owner-override поверх гейта (инструкция владельца приоритетна):** (1) гейт советовал ленту НЕ останавливать (перф) — владелец явно просил стоп → реализован **плавный ease-стоп** (v→0), не резкий, чтобы снять джанк-риск; (2) скорость — владелец просил быстрее, `LOOP_S=10s` (гейт-дефолт был 38-45s).
- **Реализация:** новый [HeroRibbon.vue](../frontend-landing/src/components/HeroRibbon.vue) — rAF-лента дублированного трека (translate3d, wrap по singleWidth), state-machine пульса (decel→zoomIn→hold→zoomOut→accel), `centreCard()` через getBoundingClientRect **только на паузе** (не каждый кадр), `mask-image` (+`-webkit-`) fade краёв, IntersectionObserver пауза оффскрина, ResizeObserver, cleanup (cancelAF + disconnect + clearZoom). Карточка: фото (object-fit cover, opacity 0→1 на @load), `.pill--points`, подпись (скрыта на мобиле). [HeroSection.vue](../frontend-landing/src/components/HeroSection.vue) — canvas заменён на `<HeroRibbon>`, позиционирование бэнда (десктоп right / мобайл bottom strip, контент top-anchored чтоб не перекрыть CTA).
- **Выпилено:** `src/webgl/cards.ts` + зависимость `ogl` (были только под старый hero) → bundle-win (WebGL-чанк ушёл).
- **Проверка:** `vue-tsc --noEmit` + `vite build` зелёные (JS 103 kB / gzip 40 kB). eslint в лендинге не установлен (пре-existing). Визуальная приёмка владельцем на dev-сервере (HMR) — OK. Глубокий adversarial-review (5 измерений) не гонялся — владелец подтвердил визуально; **остаточный риск к проверке на реальном телефоне: overlap ленты с CTA на коротких экранах** (мобайл-мат заложен, но не тестирован на девайсе).
- **Класс:** 🎨 визуал/анимация (hero).

---

## B-27 ✅ 🐞 — Android: наш таб-бар слишком прижат к низу

- **Запрос (владелец):** на Android наш нижний нав-бар вплотную к краю экрана — добавить паддинг снизу.
- **✅ Реализовано** (`mobile-design` инлайн): [TabNavigator.tsx](../mobile/src/navigation/TabNavigator.tsx) — `useSafeAreaInsets()` + `tabBottomPad = max(insets.bottom, 12)` → `tabBarStyle.paddingBottom` + `height = 54 + pad`. Floor 12 нужен, т.к. в Android edge-to-edge (B-23, скрытый нав-бар) `insets.bottom≈0` → без пола бар прилипает к краю; на iOS/gesture-nav пол уступает реальному home-indicator-инсету. tsc/eslint 0. **Эффект Android-edge-to-edge подтверждается в APK-билде** (не в Expo Go).
- **Класс:** 🐞 (chrome/layout).

---

## B-28 ✅ 🐞 — плейсхолдер «Добавить заметку о состоянии» обрезался на слове

- **Запрос (владелец):** инпут с плейсхолдером режется на «состоянии» — укоротить до «Добавить заметку о состоянии».
- **✅ Реализовано:** [UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx#L197) — было `"Добавить заметку о состоянии (необязательно)"`, суффикс `(необязательно)` переполнял инпут и эллипсился mid-word → убран. Стало ровно «Добавить заметку о состоянии».
- **Класс:** 🐞 (copy/layout).

---

## B-29 ✅ 🐞 — добавление фото по одному (нет мультивыбора)

- **Запрос (владелец):** фото приходится добавлять по одному — нужен мультивыбор.
- **✅ Реализовано** (`mobile-design` инлайн): [UploadItemScreen.pick()](../mobile/src/screens/upload/UploadItemScreen.tsx#L54) — `allowsMultipleSelection: true` + `selectionLimit = MAX_PHOTOS − выбрано`; обрабатываю ВСЕ выбранные ассеты (было `assets[0]`), крупные (>8МБ)/битые пропускаются без обрыва батча, HEIC→JPEG re-encode сохранён, финальный `slice(0,5)`. tsc/eslint 0.
- **Класс:** 🐞 (flow-friction).

---

## B-30 ✅ 🐞 — шторка «Не пропусти ответ» вылезала постоянно и не просила OS-разрешение

- **Запрос (владелец):** шторка появляется на любое действие; ощущение, что не запрашивает у устройства разрешение на пуши.
- **Корень:** флаг `pushPrePromptShown` был **module-scoped** → сбрасывался на каждом reload → шторка ре-появлялась; «Разрешить» — no-op (push SDK не подключён, D-10).
- **Гейт `product-manager` (полный):** рекомендовал **убрать** праймер до Sprint 8 (broken promise — разрешение на недоставляющую фичу). **Владелец override:** не убирать, а **починить**.
- **✅ Реализовано (owner-decision, D-10a):** persist «показали» в **secure-store** ([FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx), ключ `push_primer_shown`) → показ строго один раз навсегда, больше не лезет; «Разрешить» → **`requestPushPermission()`** ([registerForPush.ts](../mobile/src/lib/registerForPush.ts)) реально дёргает Android `POST_NOTIFICATIONS` через `PermissionsAndroid` (RN-core, без нового нативного dep). ⚠️ **Доставка пушей всё равно ждёт backend (Sprint 8, D-10)** — это «прогрев» разрешения. iOS-permission приедет с expo-notifications в Sprint 8. tsc/eslint 0.
- **Класс:** 🐞 (behavior). См. **D-10a** в DECISIONS.md.

---

## B-31 ✅ 🎨 — редизайн карточек в табе «Пропущенные» (Избранное)

- **Запрос (владелец):** карточки в табе «пропущенные» выглядят убого — редизайн.
- **Диагноз (vs FavoriteCard-референс):** мелкое 64px фото, **две конкурирующие чанки-пилюли** (категория + время), громкая solid-кнопка справа → дёшево и шумно.
- **✅ Реализовано** (`impeccable` + `mobile-design` инлайн): [MissedRow.tsx](../mobile/src/components/favorites/MissedRow.tsx) подтянут к ритму FavoriteCard — 72px фото, padding 12, **одна текстовая meta-строка** «категория · ⏱ отсчёт» (Ionicons time-outline; акцент только <12ч, «nudge, не красный»), «Вернуть» стал **мягкой accent-tint пилюлей с undo-глифом** (не громкий solid CTA; ≥44 touch). tsc/eslint 0.
- **Класс:** 🎨 (визуал).

---

## B-32 ✅ 🎨 — текст чипа с баллами перекрасить в белый

- **Запрос (владелец):** чип баллов на карточке — текст сделать белым.
- **Контраст (impeccable):** было `onAccent` (ink) на `accent` #d2718e. Белый на #d2718e = **~3.2:1** → проваливает AA для 13-14px. Решение: белый текст, как просили, но фон чипа → **`primaryDeep` #9b3a57** (брендовый цвет «Баллы», лого) → белый ≈ **6:1** (AA/AAA), читаемо + на-бренд.
- **✅ Реализовано:** [SwipeCard](../mobile/src/components/feed/SwipeCard.tsx) + [FeedCard](../mobile/src/components/feed/FeedCard.tsx) `pointsPill` bg `accent→primaryDeep`, `pointsText` `onAccent→white`. НЕ тронут `MyItemCard.revealPlus` (это `+N` зелёным `giveDeep`/`giveTint` = семантика «отдаю», не розовый чип «беру»). tsc/eslint 0.
- **Класс:** 🎨 (цвет).

---

## B-33 ✅ 🎨 — иконки таб-бара заменены на нормальные (не самодельные View-иконки)

- **Запрос (владелец):** иконки в нав-баре — на нормальные, а не рисованные вручную.
- **✅ Реализовано** (`impeccable` + `mobile-design` инлайн): [TabNavigator](../mobile/src/navigation/TabNavigator.tsx) — 4 нав-иконки с View-геометрии → **Ionicons** (`@expo/vector-icons`, уже в deps): Рядом `albums`, Избранное `heart`, Профиль `person-circle` — **outline↔filled по фокусу**; «Отдать» `add-circle` — всегда give-green + чуть крупнее (primary action, B-12). [icons.tsx](../mobile/src/components/ui/icons.tsx) подчищен (убраны 4 неиспользуемые компонента; `ItemsIcon` оставлен — он в ProfileScreen, не нав-бар). tsc/eslint 0.
- **Класс:** 🎨 (визуал).

---

## B-34 ✅ 🎨 — поднять инпут названия вещи выше выбора состояния

- **Запрос (владелец):** инпут названия — ПЕРЕД выбором состояния.
- **Гейт `ux-researcher` (полный): APPROVE** — «назови → опиши», чистый JSX-reorder без логики; must: связку Состояние+Заметка НЕ разрывать (B-21 был этот баг наоборот), фото остаются видны выше (ScrollView) → freshness-of-judgment сохранён; лейбл «Состояние» уже есть.
- **✅ Реализовано:** [UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx) — блок «Название» перенесён ПЕРЕД «Состояние»; порядок: Фото → Название → Состояние → Заметка → Категория → submit. `ready`/`submit`/`resetForm` не тронуты. Устаревший B-05-коммент обновлён. tsc/eslint 0.
- **Follow-up (не блокер, из гейта):** у инпута «Заметка о состоянии» нет `accessibilityLabel` (только placeholder) — мелкий a11y-гап, отдельным тикетом позже.
- **Класс:** 🎨/UX (порядок формы).

---

## B-35 ✅ 🐞 — заметный сигнал «хотят забрать» на устройстве дарителя

- **Запрос (владелец):** нет заметной всплывашки, когда кто-то запросил вещь дарителя (был только бейдж на «Сделки»).
- **Гейты (оба полные):** `product-manager` — APPROVE, **приоритет CRITICAL** (бьёт по 72ч-ликвидности); скоуп = транзиентный actionable-тост поверх бейджа. `ux-researcher` — APPROVE (conditional): **гибрид** (персистентный бейдж уже есть = «не потеряешь» + транзиентный тост «на флеш»); тап → **только навигация** (не `present()` из WS — B-18); копия без числа (рус. согласование) и без ПД заявителя; отдельный визуал actionable-тоста; haptic; НЕ тостить на `reconcile()`.
- **✅ Реализовано:** тост-стор ([toast.ts](../mobile/src/store/toast.ts)) расширен `variant:'action'`+`onPress`; [AppToast](../mobile/src/components/ui/AppToast.tsx) рисует action-вариант (роза-бренд `primaryDeep` + chevron, отличается от dismiss-тостов, живёт 4.5с); [useRealtime](../mobile/src/ws/useRealtime.ts) на `deal:requested` → `showToast` (1 заявка «Хотят забрать «X»», burst «Есть новые заявки, глянь в «Сделках»» — копия из ЖИВОГО `pending.length`) + `Haptics.notificationAsync(Success)` + тап-onPress. Тап → `setFavTab('deals')` (сегмент в deals-сторе, [deals.ts](../mobile/src/store/deals.ts)) + навигация → лендит на «Сделки», строка → accept-card (B-18-safe). Бейдж-фолбэк нетронут. Store-based `favTab` вместо nav-params/эффекта → **без set-state-in-effect** (правило проекта). tsc/eslint 0.
- **Fast-follow (не в этом тикете, из ux-гейта):** single-tap-to-open требует подъёма AcceptCard в root-mount (архитектурная правка). WS-флап телефона ([socket.ts](../mobile/src/ws/socket.ts) reconnect/keepalive) — отдельно.
- **Класс:** 🐞/✨ (UX-нотификация).

---

## B-36 ✅ 🐞 — iOS: инпут чата раздут по высоте (пустой multiline на maxHeight)

- **Запрос (владелец):** на айфоне инпут сообщения непонятно как вырос до больших размеров.
- **Диагноз:** `multiline` TextInput с `minHeight:44/maxHeight:120` без контролируемой высоты → iOS рендерит пустой multiline на **maxHeight (120)** вместо однострочной 44. Android не воспроизводит.
- **✅ Реализовано** (`mobile-design` инлайн): [DealChatScreen](../mobile/src/screens/deal/DealChatScreen.tsx) — контролируемая высота `inputHeight` (state=44), `onContentSizeChange` → `Math.min(120, Math.max(44, contentSize.height))`, `style={[input, {height}]}`; min/maxHeight убраны из статичного стиля. Пустой → однострочный, авто-рост при вводе до 120. tsc/eslint 0.
- **Класс:** 🐞 (iOS layout).

---

## B-37 ✅ ✨ — завершённые сделки остаются в табе «Сделки»

- **Запрос (владелец):** завершённая сделка исчезает из табы — оставлять с пометкой «завершено», опускать вниз.
- **Гейты (оба полных):** `product-manager` — APPROVE (одна таба, не отдельная «История»; **COMPLETED + CANCELLED**; без пагинации). `ux-researcher` — approve_with_changes: плоская лента `[активные, divider «Завершённые», терминальные]`; активные **zero-change**; терминальные dimmed + **цветной чип** (переиспользовать палитру statusChip); **DISPUTED остаётся активным**; тап остаётся рабочим → read-only чат; без punitive-копии.
- **✅ Реализовано (мобайл-only, бэкенд не тронут):** `getMyDeals('active')→'all'` в [FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx) (уже был на бэке `status_filter=all`→`active_only=false`); клиентский сплит active/terminal (`isTerminalDeal`) + `dealRows` с divider-сентинелом; [DealRow](../mobile/src/components/deals/DealRow.tsx) — dimmed thumb/title + чип статуса для терминальных, тап сохранён; `statusChip` вынесен из DealChatScreen в [lib/deal.ts](../mobile/src/lib/deal.ts) (общий, не дублируется) + `isTerminalDeal`. COMPLETED→зелёный «Передано», CANCELLED→серый «Отменена». tsc/eslint 0.
- **Backlog (из гейтов, не в тикете):** мягкий cap/окно 90 дней при росте истории; микро-мостик «Активных нет — вот история» когда активных 0.
- **Класс:** ✨ (UX + список сделок).

---

## B-38 ✅ 🐞 — модерация: хинт категории = числовой ID, а не имя

- **Наблюдение (при подключении Claude):** промпт «заявлена в категорию '{hint}'», но `{hint}` = `str(category_id)` (числовой FK) → модель не мапит `2` на `TOPS_BOTTOMS`, `category_consistent` не работает.
- **✅ Реализовано** (`senior-backend` инлайн): интерфейс `ModerationProvider.moderate` получил параметр **`category_key: str`**; Gemini/Anthropic `_build_request(images, category_key)` (было `str(category_id)`); [moderation_service.process_item_moderation](../backend/app/services/moderation_service.py) резолвит `category_id → Category.key` в read-блоке и прокидывает (провайдер остаётся DB-free). Категория-имя — не ПД. Тесты `_build_request` уже слали «DRESSES» (ключ) — подтверждают контракт; +2 прямых вызова обновлены. ruff/mypy/pytest (27) 0.
- **⚠️ Живой эффект — после рестарта worker'а** (ARQ не hot-reload'ит).
- **Класс:** 🐞 (качество модерации).

---

## B-39 ✅ ✨ — «Мои вещи»: действия на карточке (resubmit/delete/edit) — Phase 1 + Phase 2

- **Запрос (владелец):** с карточкой в «Моих вещах» ничего нельзя сделать (ни с REJECTED, ни с ACTIVE) — дать редактировать не-сделочные.
- **Гейты (оба полных):** `product-manager` + `ux-researcher` — APPROVE со **split**: **Phase 1** (показать существующие resubmit + delete + навигация, 0 нового бэка) закрывает тупик; **полный edit = Phase 2** (новый PATCH, свой гейт — правка фото ре-модерирует → уход из ленты → риск 72ч-ликвидности; text-edit ре-модерации не требует, т.к. модератор читает только фото). **Владелец выбрал Phase 1.**
- **✅ Реализовано (Phase 1, мобайл-only, бэкенд не тронут):** [MyItemCard](../mobile/src/components/items/MyItemCard.tsx) — «•••»→delete (не-сделочные статусы), «Исправить и отправить снова» (REJECTED, prominent) / мягкое «Пересними» (NEEDS_REVIEW) → resubmit (пересъёмка), линк «смотреть в «Сделках»» (PENDING_ACCEPTANCE/RESERVED — без destructive, воронка в deal-cancel), HANDED_OVER dimmed. [MyItemsScreen](../mobile/src/screens/items/MyItemsScreen.tsx) — ConfirmSheet + handlers; новый `deleteItem` в [api/items.ts](../mobile/src/api/items.ts). Пикер фото вынесен в общий [lib/pickItemPhotos.ts](../mobile/src/lib/pickItemPhotos.ts) (де-дуп B-29, реюз в resubmit); UploadItemScreen отрефакторен на него. Не редактируемы price/category/condition (D-02). tsc/eslint 0.
- **Phase 2 ✅ (2026-08-21, D-114):** сделана — но НЕ отдельным `PATCH`, а расширением `POST /items/{id}/resubmit` (allow-list + `ACTIVE`), как и предполагала строка «консолидировать с resubmit». Ре-модерация идёт на КАЖДОЕ сохранение (выбор владельца), но её цена зависит от правки: фото и категория не тронуты → только дешёвый текст-скрин B-40, вещь возвращается в ленту за секунды; иначе полная лестница. Дешёвый проход доступен ТОЛЬКО из ленты — иначе отказ за фото снимался бы правкой слова. Бюджет `resubmit_count` на правку живой вещи не тратится. Состояние в правке read-only (якорь анти-фарма B-05). Кебаб «•••» → лист {Редактировать, Убрать вещь}. Заодно закрыта утечка фото-сирот в S3. Подробности и разбор трёх гейтов — [DECISIONS.md D-114](DECISIONS.md).
- **Класс:** ✨ (recovery-флоу).

---

## B-40 ✅ ✨ — модерация текста (title/description), не только фото

- **Запрос (владелец):** модератор должен проверять не только фото, но и текст — чтобы в название/описание не попала запрещёнка или что-то плохое; можно отдельным дешёвым Haiku-запросом.
- **Диагноз:** `moderate(category_id, photo_keys)` слал провайдеру **только фото** — `title`/`description` не проверялись. Дыра: запрещённый/оскорбительный текст проходил.
- **Фикс (owner «без гейтов»):**
  - **`moderate_item_text(settings, *, title, description)`** в [moderation.py](../backend/app/services/moderation.py) — отдельный дешёвый проход на **claude-haiku-4-5** (`_TEXT_MODEL`), structured output через forced tool-use (`report_text_moderation` → `{prohibited, reason}`). Anthropic-only (owner'ский Claude-ключ); stub/gemini → skip (approve). **Fail-open** на любой transport-ошибке — фото остаются главным гейтом, аплоад не должен падать из-за икоты text-check'а.
  - **`process_item_moderation`** ([moderation_service.py](../backend/app/services/moderation_service.py)) запускает text-screen **ПЕРВЫМ** — prohibited текст → `REJECTED` (`REASON_TEXT[PROHIBITED]`, `moderation_meta.text`) до более дорогого vision-вызова. Идемпотентность сохранена (FOR UPDATE + PENDING-recheck).
  - **Data-min / trans-border (D-05):** за границу уходят **только** `title` + `description` (без user_id/phone/geo); промпт помечает `trans_border=True` в meta, как фото-путь.
  - **Тесты:** 5 новых в [test_moderation.py](../backend/tests/test_moderation.py) (skip-non-anthropic / approve-clean+data-min / reject-prohibited / fail-open / prompt-data-min). Autouse-фикстура `_stub_neuro_provider` в conftest форсит `neuro_provider=stub` (через `setattr` синглтона, НЕ `cache_clear`) → в тестах никаких живых Anthropic-вызовов.
- **Верификация:** `ruff check .` ✅ · `mypy app` ✅ (84 files) · `pytest` ✅ 229 passed.
- **Класс:** ✨ (новая способность модерации). Гейт: `product-manager` + `license-engineer` (нейромодерация; owner «без гейтов»).

---

## B-41 ✅ 🐞 — маска +7 на вводе номера телефона

- **Запрос (владелец):** на экране ввода телефона должна быть маска с `+7` (префикс зафиксирован, вводятся только 10 цифр).
- **Гипотеза фикса:** маскированный инпут (`+7 (___) ___-__-__`), `+7` не стирается, клавиатура `phone-pad`, наружу — E.164 `+7XXXXXXXXXX`. Бэк уже ждёт `+7…` (см. `/auth/request-code`).
- **Класс:** 🐞 (UX-ввод). Гейт: лёгкий `mobile-design`.

---

## B-42 ✅ 🐞 — нет повторной отправки кода (resend)

- **Запрос (владелец):** если код не пришёл за минуту — нет возможности запросить его ещё раз.
- **Диагноз:** `/auth/request-code` возвращает `resend_in: 60` (кулдаун есть), но на экране кода нет кнопки «Отправить снова» с обратным отсчётом.
- **Гипотеза фикса:** на CodeScreen таймер `resend_in` → по нулям активная кнопка «Отправить код снова» → повторный `request-code` (в dev показываем новый `dev_code`).
- **Класс:** 🐞 (auth UX + повторный вызов существующей ручки). Гейт: лёгкий `mobile-design` (+ сверить `SMS_MAX_REQUESTS_PER_DAY`).

---

## B-43 ✅ 🎨 — нет лого на экранах телефона и кода

- **Запрос (владелец):** на экранах ввода номера и кода нет лого — взять анимированный «swap swap» как на лендинге.
- **Гипотеза фикса:** переиспользовать анимацию лого лендинга (адаптировать под RN/Reanimated), поставить в шапку auth-экранов; учесть reduced-motion.
- **Класс:** 🎨 (визуал/бренд). Гейт: `impeccable` + `mobile-design` (перенос анимации в RN).

---

## B-44 ✅ 🎨 — текст в розовых чипах должен быть белым

- **Запрос (владелец):** весь текст в розовых (accent) чипах — белым.
- **Диагноз:** часть чипов рендерит тёмный/`accentDeep` текст на розовом фоне → контраст/читаемость (ср. B-32: pointsPill уже перевели на white).
- **Гипотеза фикса:** сквозная ревизия чипов на `accent`-фоне → `color.white`, проверить контраст ≥4.5:1.
- **Класс:** 🎨 (контраст). Гейт: `impeccable`.

---

## B-45 ✅ 🎨 — лишний чип «твой город» на карточке свайпера

- **Запрос (владелец):** непонятно зачем чип «твой город» на карточке свайпа, если мы всегда показываем ЕГО (владельца) город.
- **Диагноз:** вещь в ленте всегда в городе владельца (гиперлокальность, D-03) → чип «твой город» не несёт информации / путает.
- **Гипотеза фикса:** убрать чип (или заменить на район/расстояние, если решим показывать дистанцию) — решение за ux/PM.
- **Класс:** 🎨 (упрощение UI). Гейт: `ux-researcher` + `impeccable`.

---

## B-46 ✅ ✨ — нет фактического запроса гео и определения города по гео

- **Запрос (владелец):** нет реального запроса геолокации и определения города по координатам.
- **Диагноз:** гео-трекер обязателен (D-03: лента/раздача по `district`), но permission-запрос + reverse-geocode (координаты → город/район) фактически не реализованы.
- **Гипотеза фикса:** `expo-location` — запрос foreground-permission → координаты → reverse-geocode в город/район → шлём `lat/lon/district` на бэк; fallback на ручной выбор города/района при отказе (D-03). ⚠️ Гео = ПД: отдельная цель в согласии (152-ФЗ).
- **Гранулярность (владелец):** лента на альфе — **по городу**, не по району (проще для малого пула вещей). District-кольца (`_ADJACENCY`) остаются dormant до плотной фазы.
- **Реализовано:**
  - Бэк — БЕЗ внешнего геокодера: `resolve_city(lat, lon)` в [geo.py](../backend/app/services/geo.py) по таблице центров 30 городов РФ (`CITY_CENTERS`, ODbL-референс) + планарная дистанция (`_CITY_MATCH_KM = 120`). `PATCH /users/me` при наличии координат авто-резолвит город в `user.city`/`user.district` (под gate `geo_consent`, 152-ФЗ). Точка вне гео запуска → `district` не ставится (клиент → ручной выбор). Тесты: [test_users_geo.py](../backend/tests/test_users_geo.py) (8, зелёные).
  - Мобилка — `expo-location`: `FeedScreen.onAllowGeo` запрашивает permission → `getCurrentPositionAsync` → `updateLocation(lat, lon)` (`PATCH /users/me`) → `setDistrict(user.district)`; отказ → ручной пикер города. `app.json` += `expo-location` plugin (permission-копия «точный адрес не храним»).
- **Класс:** ✨ (новая фича, ядро D-03). Гейт: `legal-advisor` (гео-ПД) + `product-manager` + `ux-researcher` + `license-engineer` (гео/reverse-geocode провайдер) — approve; выбран свой city-centroid резолвер (без стороннего геокодера).

---

## B-47 ✅ 🎨 — маловат правый отступ сегмент-контрола «Избранное» (кривит)

- **Запрос (владелец):** на экране «Избранное» справа у сегмент-переключателя (Сохранённые/Сделки/Пропущенные) отступ маловат — создаёт впечатление кривости.
- **Диагноз (предв.):** `segmentWrap` в [FavoritesScreen.tsx](../mobile/src/screens/favorites/FavoritesScreen.tsx) — симметричный `paddingHorizontal: space.gutter`; сам [Segmented.tsx](../mobile/src/components/ui/Segmented.tsx) тоже симметричен (`track padding 4`, сегменты `flex:1`, лейбл без горизонтального паддинга). Перекос скорее перцептивный: последний (самый длинный) лейбл «Пропущенные» неактивен → нет белой пилюли-рамки, и текст подходит близко к правому скруглению трека, тогда как слева взгляд «заякорен» активной белой пилюлей «Сохранённые».
- **Гипотеза фикса:** выровнять визуальный отступ слева/справа — доб. горизонтальный паддинг внутри сегментов (`seg paddingHorizontal`) / min-side, либо укоротить лейбл «Пропущенные»; пиксельно свериться, что `Screen` не даёт асимметричный правый gutter и трек не режется по краю.
- **Класс:** 🎨 (визуал/выравнивание). Гейт: `impeccable` + `mobile-design`.

---

## B-48 ✅ ✨ — переключение табов «Избранное» горизонтальным свайпом (в любом месте экрана)

- **Запрос (владелец):** табы «Избранного» (Сохранённые/Сделки/Пропущенные) должны переключаться свайпом влево-вправо — причём свайпом в ЛЮБОМ месте экрана, не только по сегмент-контролу. Уточнение: экран **оставить как есть**, просто добавить хендл свайпа как переключатель (в дополнение к тапу).
- **Реализовано:** `Gesture.Pan()` (react-native-gesture-handler, как в SwipeDeck) оборачивает весь контент [FavoritesScreen](../mobile/src/screens/favorites/FavoritesScreen.tsx) в `GestureDetector`. `activeOffsetX([-20,20])` — жест берётся только на чётко-горизонтальном драге; `failOffsetY([-15,15])` — вертикальный уступает скроллу FlatList / pull-to-refresh (нет конфликта). Свайп-порог: `|translationX|≥40` **или** `|velocityX|≥500`. Влево → следующий сегмент, вправо → предыдущий (saved→deals→missed), на краях no-op; общий `favTab`-стор (B-35), синхрон с `Segmented`. `runOnJS` → onEnd дёргает стор напрямую. Без анимации перехода (как тап — мгновенно, «оставить как есть»).
- **Диагноз конфликтов (mobile-design):** проверено — строки НЕ используют горизонтальный Swipeable (`MissedRow` «Вернуть» = кнопка, `DealRow` = тап), так что единственный сосед-жест — вертикальный скролл, снят `failOffsetY`.
- **Класс:** ✨ (новый жест/интеракция). Гейт: `mobile-design` (жесты/конфликты — применён) + `ux-researcher` (продукт задан владельцем явно). tsc/eslint зелёные.

---

## B-49 ✅ 🎨 — убрать слово «Надёжность» как подпись рейтинга

- **Запрос (владелец):** слово «Надёжность» как мерило рейтинга юзера убрать — показывать рейтинг просто без подписи.
- **Диагноз:** лейбл «Надёжность» стоит рядом со значением рейтинга в ДВУХ местах: [ProfileScreen.tsx:258](../mobile/src/screens/profile/ProfileScreen.tsx#L258) (`ratingLabel`) и [PartnerSheet.tsx:72](../mobile/src/components/deals/PartnerSheet.tsx#L72) (`relLabel`).
- **Гипотеза фикса:** убрать оба лейбла «Надёжность» — оставить только само значение (звёзды/число).
- **⚠️ НЕ трогать без отдельного решения:** описательные фразы с «надёжность» — это не лейбл-мерило, а копирайт: ProfileScreen:349 (хинт «Рейтинг надёжности растёт…») и D-14 cancel-shim в [deal.ts](../mobile/src/lib/deal.ts) («повлияет на показатель надёжности» — юр-смягчённая формулировка, «never штраф»). Их менять — отдельный gate (PM/legal).
- **Класс:** 🎨 (копирайт/лейбл). Гейт: лёгкий `ux-researcher` (продуктовая терминология доверия).

---

## B-50 ✅ 🎨 — шеврон у «Сменить» выровнен по низу слова (не по оптическому центру)

- **Запрос (владелец):** в карточке «Город / Москва» стрелка (шеврон) у «Сменить» выровнена по низу слова.
- **Диагноз:** шеврон — border-trick `View` ([ProfileScreen.tsx:521](../mobile/src/screens/profile/ProfileScreen.tsx#L521): `7×7`, `borderTop/Right 2px`, `rotate 45deg`) в `cityAction` с `alignItems: 'center'`. Он центрируется по ТЕКСТОВОМУ боксу строки, но «Сменить» без нижних выносных элементов → глиф-ink сидит в верхней части line-box, и центрированный по боксу шеврон читается прибитым к низу букв.
- **Гипотеза фикса:** приподнять шеврон к оптическому центру текста — `marginBottom: ~2` на `chevron` (в flex-row с center это сдвигает вверх) или `translateY` после `rotate`; либо заменить border-trick на Ionicons `chevron-forward` (корректные метрики). Свериться пиксельно.
- **Класс:** 🎨 (оптическое выравнивание). Гейт: `impeccable` (+ `mobile-design`).

---

## B-51 ✅ 🎨 — переименовать состояние «Поношенное» → «С историей»

- **Запрос (владелец):** категорию состояния «Поношеное» изменить на «С историей».
- **Диагноз:** это лейбл состояния `FAIR` в [itemText.ts](../mobile/src/lib/itemText.ts): `title: 'Поношенное'` (L17, опция выбора при загрузке) + короткий `FAIR: 'поношенное'` (L9). Ещё две описательные фразы используют прилагательное «поношенная»: L71 (points-копирайт «Вещь поношенная, поэтому +N баллов») и L80 («Поношенная, но в дело…»).
- **Гипотеза фикса:** `FAIR`-лейбл → «С историей» (L9/L17). Для консистентности переформулировать и прозу (L71/L80) под мягкую подачу («с историей» вместо «поношенная»), иначе лейбл и текст рассинхронятся. Только фронт — бэк оперирует enum `FAIR`, не лейблом (⚠️ D-02 `condition_factor FAIR 0.8` НЕ меняется, меняется только подача).
- **Класс:** 🎨 (копирайт/подача состояния). Гейт: лёгкий `ux-researcher`/`technical-writer` (терминология состояния влияет на честность декларации → цену D-02) + `impeccable`.

---

## B-52 ✅ 🎨 — описание состояния «Хорошее» → «Носили аккуратно, дефектов нет»

- **Запрос (владелец):** для состояния «Хорошее» (GOOD) сделать описание «Носили аккуратно, дефектов нет» — на экране загрузки вещи.
- **Диагноз:** это `hint` опции `GOOD` в пикере состояния (экран загрузки) — [itemText.ts:16](../mobile/src/lib/itemText.ts#L16): сейчас `hint: 'Ношеное, опрятное, без дефектов'`.
- **Гипотеза фикса:** заменить hint GOOD → `'Носили аккуратно, дефектов нет'`. Идёт в комплекте с [[B-51]] (тот же `conditionOptions`-пикер). Только фронт, enum/цена не меняются.
- **Класс:** 🎨 (копирайт пикера состояния). Гейт: лёгкий `ux-researcher`/`technical-writer`.

---

## B-53 ✅ ✨ — модерация: несколько вещей на фото + лестница эскалации (минимизация человека)

- **Запрос (владелец):** модератор не умеет определять, СКОЛЬКО вещей на фото. Нужна отдельная категория реджекта, когда он видит несколько вещей И в названии/заметке не указано, какую именно отдают. Кейс: отдаёт блузку, а грузит зеркальное фото, где видно и штаны, и блузку → непонятно, что именно отдаётся. Идея: реджектить и просить указать, что именно отдаёт, затем прогонять ещё раз уже с этим комментом. **Владелец просил прогнать через гейты.**
- **Диагноз:** vision-промпт ([moderation.py](../backend/app/services/moderation.py)) подтверждает категорию/состояние/запрещёнку, но НЕ считает число отдельных вещей и НЕ сверяет, дизамбигуирует ли `title`/`description` конкретный предмет. `RejectionReason` = {PHOTO_UNCLEAR, WRONG_CATEGORY, PROHIBITED} — нет «несколько вещей, не ясно какую».
- **Вердикт гейтов (PM ✅ APPROVE / ux 🔶 REVISE / BA 🔶 REVISE → сведено: строить, но НЕ жёстким авто-реджектом):**
  - **Роутинг по уверенности:** уверенно-несколько + не-уточнено → `REJECTED(AMBIGUOUS_MULTIPLE_ITEMS)`; пограничное/low-confidence → `NEEDS_REVIEW` (переиспользуем D-27, не штрафуем шаткий сигнал; зеркальное селфи — дефолт аудитории, не edge-case).
  - **Ложные срабатывания гасим:** манекен/модель/зеркальное отражение ≠ вторая вещь; бытовой фон не в фокусе ≠ лот; парный лот категории (купальник верх+низ, костюм) → `is_standard_multi_piece_set`; 5 фото одной вещи ≠ 5 вещей; аксессуар (сумка/ремень) — `primary_item` vs `accessory`.
  - **Провайдер-контракт:** `moderate()` += `title`/`description`; промпт возвращает СЫРЫЕ сигналы (`visible_item_count`, `items_matching_declared_category`, `is_standard_multi_piece_set`, `visible_item_labels`, `text_names_specific_item`, `item_count_confidence`); финальный вердикт — pure-функция `_resolve_multiple_items` (по образцу `_resolve_effective_condition`), не голый LLM-булев (D-29).
  - **Resubmit-контракт (ключевая правка):** `POST /items/{id}/resubmit` — `photos` опциональны + опц. `title`/`description` (валидация как на create). Риск НИЗКИЙ: вещь уже REJECTED, вне ленты, 72ч не идут (≠ отложенный B-39 Phase 2 про ACTIVE-edit). Общий лимит `resubmit_count ≤2` без спецкейса.
  - **Слот уточнения — существующее поле `description`** (уже в контракте, мобилка его не шлёт; B-40 его уже сканирует) — новой колонки не нужно. Новый `RejectionReason.AMBIGUOUS_MULTIPLE_ITEMS` — БЕЗ миграции (reason не персистится как DB-тип).
  - **Mobile:** на REJECTED-карточке при этой причине — явное поле «Какую вещь отдаёшь?» (плейсхолдер «Например: синяя блузка») → resubmit с `description` без пересъёмки, CTA «Уточнить и отправить»; + превентивный статичный хинт под «Название» (+ one-time coach-mark).
  - **Копирайт:** ненаказательный, отдельно от PROHIBITED/«правила сообщества» (финал — ux/technical-writer).
  - **Аудит:** `moderation_meta.multiple_items` (сырьё + резолв) + append-only `ambiguous_history` (title/description/вердикт на попытку).
  - **Тесты:** pure-func ветки + 8 Gherkin (вкл. ложные срабатывания) + апдейт data-min регресса (title/description допустимы; user_id/phone/geo — нет).
  - **⚠️ Owner-call (лёгкий FYI):** title/description теперь идут в VISION-вызов — для Gemini это новый data-flow (для Anthropic уже уходят через B-40). Данные — про вещь, не ПД юзера. `license-engineer` FYI по HARD RULE #1; owner risk-posture допускает proceed.
- **РЕАЛИЗОВАНО (после доп. владельческих директив «минимизируем человека ВО ВСЕХ путях» + «можно дробить нейро-запросы» и адверсариальной перепроверки плана 5-агентным воркфлоу — все 5 REVISE, учтено):**
  - **Лестница эскалации** ([moderation_service.py](../backend/app/services/moderation_service.py)): Tier 0 — основной **photo-only** vision-вызов; Tier 1 — типизированные ретраи транзиентов (timeout/429/5xx/кривой JSON; 4xx и refusal — HTTP 200 `stop_reason='refusal'` — НЕ ретраятся); Tier 2 — ОДНА фокус-перечитка той же моделью (low-conf состояние/категория, UNUSABLE→`unpriceable`, спорный счёт вещей); Tier 3 — человек ТОЛЬКО при исчерпании (transient_exhausted / count_uncertain / tier_disagreement / low_confidence / budget / deadline / borderline-flag). Safety-оси монотонны — никакой tier не отмывает prohibited/needs_review.
  - **Мультивещь:** схема += `distinct_item_labels`(RU)/`visible_item_count`/`items_matching_declared_category`/`same_type_lot`/`is_standard_multi_piece_set`/`item_count_confidence`; вердикт — pure `_resolve_multiple_items` (манекен/зеркало/фон/комплект/однотипный лот/категория-называет-вещь → подавление). Уверенно-несколько + текст не называет → `REJECTED(AMBIGUOUS_MULTIPLE)` с чип-лейблами; называет (Haiku text-match c nonce-фенсингом, fail-closed) → фокус-переоценка названной вещи → ACTIVE.
  - **Инъекция-изоляция (критик-гейт):** title/description НИКОГДА не входят в vision-вызов (prohibited решается photo-only); текст — только в отдельный Haiku-match с nonce-делимитерами; лейблы чипов проходят `_clean_item_labels` (NFKC, zero-width/bidi-strip, чарсет-whitelist, анти-фишинг тг/http/@/+7, ≤24 симв, ≤4 шт).
  - **Clarify-флоу:** resubmit — фото ОПЦИОНАЛЬНЫ + опц. `title`/`description`/`clarify_label` (санитайз на API, 422 с дружелюбным текстом); выбор пишется структурно в `moderation_meta.multiple_items.user_selected_item` + дописывается «Отдаю: …» в description (виден B-40-скрину); тратит общий `resubmit_count` (анти-инъекционный лимит). Мобилка ([MyItemCard](../mobile/src/components/items/MyItemCard.tsx)): «Какую вещь отдаёшь?» — чипы **select-then-commit** (попытка невозвратна) + «Другая вещь…» inline-инпут + CTA «Уточнить и отправить» + reassurance «Фото переснимать не нужно…» + предупреждение о последней попытке + ghost «Или пересними фото»; busy per-card.
  - **Cost/DoS-гарды:** `MAX_VISION_CALLS_PER_PASS=6` + wall-clock 150s (исчерпание → человек, не fail-open); `WorkerSettings.job_timeout` вычисляется из конфига (420s), `max_tries=2`; PENDING-recheck между тирами; свипер `sweep_stuck_pending` (каждые 30 мин, >2ч PENDING → NEEDS_REVIEW, по `meta.pending_since`); per-user дневной лимит загрузок (`items_max_uploads_per_day=30`, Valkey; щедрый — расхламление 25 вещей за вечер = целевая персона).
  - **Контракты:** `ItemRead` += `rejected_reason_code`/`clarify_options`/`resubmits_left`; WS `item:moderated` += `reason_code`/`clarify_options`; `moderation_meta` теперь MERGE (не overwrite) + append-only `attempts`-история; `item_max_resubmits` вынесен в Settings.
  - **Тесты:** +20 (санитайзер вкл. bidi/фишинг; pure-ветки resolve/combine; ретраи 1+2/no-retry-permanent; e2e лестницы скриптовым провайдером: ambiguous→чипы, title-match→focused-approve, clarify-pass→focused, uncertain→2-я читка→human/approve, transient→human; meta-history через 2 прохода). **249 passed · ruff ✅ · mypy ✅ (84 files) · tsc/eslint ✅.**
- **Класс:** ✨ (модерация: лестница эскалации + мультивещь + clarify-resubmit). Гейты пройдены (PM+ux+BA) + 5-агентная адверсариальная верификация плана.

---

## B-54 📝 ✨ ЭПИК — система ачивок (достижений) пользователя

- **Запрос (владелец, «не баг а фича»):**
  - **Профиль:** ряд значков-ачивок, видны и владельцу, и ДРУГИМ юзерам (в чужом профиле). Тап по значку → шторка (bottom sheet) с укрупнёнными ачивками + описанием, переключение по свайпу.
  - **Момент получения:** full-screen backdrop (затемняет экран), по центру анимация получения ачивки, снизу описание.
  - Владелец: **нужны гейты + impeccable.**
- **Контекст:** сущности ачивок нет. Затрагивает: новую модель (Achievement + UserAchievement), триггеры начисления (за что?), API (свой/чужой профиль отдаёт список), realtime/WS (событие «получена ачивка» → earn-анимация), мобилку (badge-row в профиле, свайп-шторка, full-screen earn-overlay), дизайн значков.
- **Вердикт гейтов (PM ✅усл / ux ✅ R-1..R-13 / BA ✅ 3 усл → все APPROVE, план готов):**
  - **Экономический файрвол (единогласно):** ачивка ≠ валюта. НОЛЬ баллов, `achievement_service` НИКОГДА не зовёт `points_service`/ledger; регресс-тест «0 PointsTransaction». Badge-row (публично, сверху профиля) визуально РАЗНЕСён с балансом (приватно, снизу).
  - **Earn-момент (ux, разворот исходной идеи):** НЕ форсить full-screen прямо по WS (урок B-18: `present()` из WS-колбэка ненадёжен + нельзя врезаться поверх свайпа/чата). Двухступенчато: WS `achievement:earned` → стор `pendingAchievements` → ненавязчивый тост → тап (реальный жест) открывает full-screen оверлей; проигнорил → значок «загорается» в профиле. Dismiss всегда, один haptic, reduced-motion→fade, несколько разом → ОДИН оверлей со свайпом.
  - **Модель данных (BA):** `achievements` (каталог: key/title/description/icon_key=бандл-ассет/sort_order/is_active/is_secret) + `user_achievements` (user_id, achievement_key, seen_at, created_at=earned_at). Идемпотентность = `UNIQUE(user_id, achievement_key)` + `ON CONFLICT DO NOTHING`. Сид — код (`ACHIEVEMENT_SEED`, паттерн `category_service.seed_categories`), Alembic только схема.
  - **Начисление (BA):** `achievement_service.evaluate(session, user_id, trigger)` СИНХРОННО в той же транзакции, что и факт (colocate с `rating_service.recompute` в `deal_service._settle_to_giver`), НЕ ARQ, НЕ generic engine. Возвращает список НОВЫХ грантов → WS-фанаут ПОСЛЕ коммита (паттерн `_broadcast` в api/deals). `analytics.emit("achievement_earned")`.
  - **API:** `GET /achievements/catalog` (публичный, все строки вкл. retired), `GET /users/me/achievements` (свои + seen_at), `POST /users/me/achievements/{key}/seen` (идемпотентно). Reconnect — REST источник правды по unseen (паттерн B-16), WS не переигрывается.
  - **Приватность (152-ФЗ):** другим публично — ТОЛЬКО `achievement_key` (без earned_at/seen_at — метка раскрывает паттерн). Никаких ачивок из disputes/cancels/penalty. Существующее согласие (сделки/signup) покрывает, legal — FYI.
  - **MVP-каталог (страмен, PM финализирует):** `signup_verified`, `first_give`, `give_5`, `give_20`, `fast_handover`(<Nч), `trusted_10`. Все позитивные, count/speed. Мягкие глифы (сердце/дом/рука/лист), без трофеев/LVL/XP. Копирайт: «Вещь нашла новый дом», «Быстрые руки», «Тебе доверяют».
  - **Видимость → ✅ РЕШЕНО владельцем (A):** значки видны ТОЛЬКО в контексте сделки/заявки — расширить вайтлистнутые `CounterpartyProfile`(B-19)/`IncomingRequester`(B-16) += `achievement_keys`. НЕ заводить публичный `GET /users/{id}` (сохраняем анти-энумерацию D-40). Вариант (B) полный публичный профиль — отклонён.
  - **Приоритет → ✅ РЕШЕНО (бэклог / Phase 1a):** косметика, НЕ драйвер 72ч-ликвидности → строить после Sprint 8-close + валидации ликвидности. Эпик ~2-3 спринта. Не в текущем MVP.
- **Класс:** ✨ ЭПИК. Гейты пройдены (PM+ux+BA — все APPROVE), развилки решены (A + бэклог), план готов к реализации в Phase 1a. `impeccable` — на дизайн-фазе.

---

## B-55 ✅ ✨ ЭПИК — адрес вещи точкой на Яндекс.Карте + Airbnb-обфускация локации

- **Запрос (владелец):**
  - При добавлении вещи по дефолту привязываем к городу юзера (как сейчас). Внизу экрана загрузки — кнопка «добавить адрес» через выставление точки на карте (**Яндекс.Карты**).
  - **(1) Airbnb-стиль:** НЕ показывать точный адрес другим юзерам — показывать кружок «примерно здесь», чтобы не палить точный адрес.
  - **(2)** Тому, кто добавляет вещь, явно дать понять, что его точный адрес НЕ спалится.
  - **(3)** Районы в карточках теперь тянуть с гео (если указан); если не указан — гео не показывать.
- **Связь:** расширяет/поглощает [[B-46]] (запрос гео + город по гео); связан с [[B-45]] (скрыт чип «твой город»). Ядро D-03 (гео district-binary, гео-трекер).
- **Затрагивает:**
  - **Новый SaaS — Яндекс.Карты** (MapKit SDK / JS API в WebView; Expo — config-plugin или WebView). RF-резидент → плюс для 152-ФЗ.
  - **ПД — точная локация:** храним точный lat/lon приватно на сервере, наружу отдаём ТОЛЬКО обфусцированную точку/кружок (стабильный per-item сдвиг в радиусе ~200-500м, как Airbnb — НЕ рандом на запрос, иначе триангуляция). Отдельная цель согласия.
  - **Мобилка:** map-picker на экране загрузки, кружок в карточке/детали, reassurance-копирайт.
  - **Бэк:** `Item` += точный lat/lon (приватный) + публичный обфусцированный; derive `district` из точки.
- **Вердикт гейтов (PM ✅усл / legal ✅усл / license 🔶REVISE / ux ✅ R-1..R-9 / BA 🔶план готов):**
  - **PM:** Phase-очерёдность **B-46 (гео юзера) → B-55 Phase 1a** (кнопка→точка→кружок; тяжёлый map-UI — Phase 2); опциональность точки — hard rule; вместе ≈ 1 спринт. Приоритет: B-46 → B-55 → B-48 → B-54.
  - **Legal:** новая **цель согласия «2б»** — point-of-use в момент «Добавить место» (как try-on, без version-bump); кружок юридически ВСЁ ЕЩЁ ПД (сдвиг ≠ «обезличивание», в UI так не писать); **сдвиг строго per-item** (per-user → триангуляция усреднением); платформа **НЕ показывает точную точку контрагенту** даже после accept (safety женской аудитории) — обмен только вручную в чате, автопоказ = отдельная фича с гейтом; retention: purge точки ≤7 дней после terminal (расширить D-32); точка исключена из модерации/аналитики/логов; Яндекс (если используется) → в список получателей ПД.
  - **License (REVISE, 2 блокера против «просто Яндекс»):** (1) оферта Яндекс-геокодера ЗАПРЕЩАЕТ постоянное хранение результатов (кэш ≤30 дней) — «district из геокодера в БД» = нарушение → отзыв ключа; (2) нативный MapKit (react-native-yamap: пустая лицензия, стар, без New Arch) плохо ложится на Expo SDK 56/RN 0.85; бонус: бесплатный тариф = **1000 DAU** = ровно наш альфа-потолок. **Рекомендация: MapLibre (BSD-2, New-Arch, Expo-plugin) + self-hosted OSM-тайлы + Nominatim на Timeweb** — district хранить можно (ODbL), ноль DAU-лимитов, RF-резидент, Яндекс не нужен и в списке получателей ПД. Интерим: Яндекс JS API в WebView + Static API только в детали + геокодер НЕ пишет в БД.
  - **UX (R-1..R-9):** лейбл «Место передачи» (не «адрес»!), row-паттерн внизу формы («Необязательно · увидят только район, не адрес»); пикер — **full-screen push, НЕ bottom sheet** (класс жестового бага B-13/SwipeDeck); пин в центре, карта под ним; старт — центр района из профиля, НЕ живой GPS; на пикере одновременно пин «Видна только тебе» + кружок «Что увидят другие» (превью-доверие, требует детерминированного сдвига и на клиенте); кружок — только в шторке-детали, подпись БЕЗ цифр («Примерно здесь · Точное место обсудите в чате»); без точки — молчаливая деградация; **R-9: клиент никогда не получает точный lat/lon обратно**.
  - **BA (план готов):** `Item.lat/lon` уже есть (приватные, нигде не сериализуются) — переиспользуем + новый флаг `geo_pinned` (одна миграция); обфускация **на лету** (не материализуется): `HMAC(ITEM_GEO_SECRET, item_id)` → угол+сдвиг в кольце 140–260 м внутри кружка R=400 м (точка всегда внутри, не в центре, не восстановима без секрета); **geo-tamper (Sprint-2 finding) переоткрывается узкой валидируемой щелью**: gate по geo_consent + точка в городе юзера + сверка заявленного district с центроидом (`422 geo_pin_out_of_city / _district_mismatch / _incomplete`); **district БЕЗ геокодера** — гибрид: мобилка шлёт точку + district из пикера районов города, бэк сверяет по своей таблице центроидов (снимает license-блокер №1 при ЛЮБОМ провайдере); контракты: `ItemRead` += `has_precise_location`/`approx_lat`/`approx_lon`/`approx_radius_m` (только on-the-fly), **FeedItemRead без изменений** (кружок только в детали); 8 Gherkin. ⚠️ **Blocking gap: центроиды районов есть только для 3 районов Москвы (placeholder)** — нужен датасет районов на launch-города.
  - **Провайдер → ⚠️ РАЗВОРОТ владельцем (2026-07-05): Яндекс MapKit, НЕ MapLibre** (D-43). Причина: Яндекс привычнее аудитории РФ, self-hosting тайлов — лишний ops. Технический блокер снят — `react-native-yamap-plus` **v6.9.1** (обновл. 2026-05) = New Architecture + Expo config-plugin + нативные `Circle`/`Marker`. License-блокеры пересмотрены: геокодер Яндекса НЕ используется (свой `resolve_city`, B-46) → ToS-хранение неприменимо; 1000-DAU — будущий счёт, не блокер альфы. 152-ФЗ: Яндекс РФ-резидент → без трансграничной передачи (проще Gemini). Цена: API-ключ MapKit (env), уход с Expo Go на dev-client (prebuild+EAS), config-plugin.
- **Реализовано:**
  - **Бэк (провайдеро-независимый):** `Item.geo_pinned` (миграция `1f090486fa45`) + приватные `lat/lon`; `obfuscate_point(secret, item_id, lat, lon)` в [geo.py](../backend/app/services/geo.py) — HMAC-SHA256 **per-item** (не per-user → без триангуляции), сдвиг 140–260 м, кружок R=400 (точка всегда внутри, не в центре), на лету; `POST /items` += `pin_lat/pin_lon` с валидацией (`geo_pin_incomplete`/`geo_consent_required`/`geo_pin_out_of_city`); `ItemRead`/`FavoriteItemRead` += `has_precise_location`/`approx_*` (истинные lat/lon НИКОГДА не сериализуются); `ITEM_GEO_SECRET` env + prod-guard; retention `purge_precise_geo` (D-32-clock). Тесты: [test_items_geo_pin.py](../backend/tests/test_items_geo_pin.py) (11) + favorites-circle (1) — зелёные.
  - **Мобилка:** `react-native-yamap-plus` + config-plugin в [app.json](../mobile/app.json) (+ `expo-build-properties` minSdk 26, ACCESS_*_LOCATION); `initYandexMaps()` в App (гейт `MAPS_ENABLED` = наличие `EXPO_PUBLIC_YANDEX_MAPKIT_KEY` → в Expo Go без ключа фича скрыта, ничего нативного не трогается); [PickupLocationPicker.tsx](../mobile/src/components/upload/PickupLocationPicker.tsx) — full-screen, пин по центру, гео-корректный превью-кружок 400 м + честная копия «центр сдвигаем, точку не показываем»; строка «Место передачи» (не «адрес») в [UploadItemScreen](../mobile/src/screens/upload/UploadItemScreen.tsx) (опционально, gate `MAPS_ENABLED`); получательский кружок в [FavoriteDetailSheet](../mobile/src/components/favorites/FavoriteDetailSheet.tsx) из серверных `approx_*` (только в детали, НЕ на свайп-карточке — ux R). tsc/eslint зелёные (патч `@ts-nocheck` на 1 internal-файл либы через patch-package — RN-0.85 Fabric-ref type-gap, не рантайм).
  - **Legal:** Цель 2б в [privacy.md](../backend/app/legal/privacy.md)/[pd-consent.md](../backend/app/legal/pd-consent.md), Яндекс добавлен процессором (РФ, без trans-border). Решение **D-43**.
- **✅ Собрано и проверено на dev-client (iOS-сим, 2026-07-05):** карта рисуется, пин + кружок + тайлы работают, ключ MapKit подставляется Metro'ом из `.env`. Путь сборки и подводные камни (Xcode 26.0.1 / Swift 6.2):
  - **`MAPS_ENABLED` ужесточён:** `ключ есть И TurboModuleRegistry.get('RTNSearchModule') != null` (проба нативного модуля, не только ключа) → в Expo Go карта скрыта и НЕ падает, даже если ключ в `.env` (иначе барел либы дёргает `getEnforcing` на импорте → краш). Все импорты `react-native-yamap-plus` — ленивые (`require` за флагом): `PickupLocationPicker` + новый `PickupZoneMap` — единственные листы, статически импортящие либу.
  - **Патч Expo под Xcode 26 (issue #46242):** `patches/expo-modules-jsi+56.0.11.patch` (patch-package, postinstall) — `weak let runtime` → `nonisolated(unsafe) weak var runtime` (Swift 6.2: weak требует var + Sendable-класс запрещает mutable-var). SDK 56 требует Xcode 26.x (не старее). Без патча `expo run:ios` падал на компиляции `ExpoModulesJSI`.
  - **Яндекс-карта на iOS-СИМУЛЯТОРЕ** падает при рендере: MoltenVK-рендерер трогает `CAMetalLayer` из фонового потока → **Main Thread Checker** (debug-диагностика) делает из этого краш. Закрыто config-плагином [withDisableMainThreadChecker.js](../mobile/plugins/withDisableMainThreadChecker.js): снимает `enableMainThreadChecker` в debug-схеме, но **только если в env есть `SWAP_DISABLE_MAIN_THREAD_CHECKER`** (локальный `.env` владельца, gitignored) → влияет лишь на локальные debug-сборки владельца, не на CI/других/release. В **release чекера нет вообще** → боевые юзеры не затронуты никогда.
- **Пост-релизные правки гео/пикера (owner-directed, 2026-07-05):** пикер центрируется на ГОРОДЕ юзера (`mobile/src/lib/cityCenters.ts` — зеркало backend CITY_CENTERS; GPS перецентрирует только если точка в городе запуска — чинит «улёт в Cupertino» на симе); зум — только пинч (кнопки убраны); **город обязателен для отдачи**: на публикации без города берём город из пина (`resolveCity`) или открываем `GeoPicker`-шторку и публикуем после выбора (из пина берём только НАЗВАНИЕ города — точные координаты без geo-согласия не сохраняются). Фид на город уже завязан. **Визуал (owner-feedback):** круг + пин перекрашены в фирменный розовый (`accentDeep`, как круг получателя — единообразно, не зелёный `give`); стартовый зум 16→14.5, чтобы весь 400-м круг помещался в кадр и читался как зона, а не дуга.
- **Класс:** ✨ ЭПИК. Гейты пройдены (5/5) + разворот провайдера (D-43, owner). Бэк+мобилка+legal реализованы и проверены; остаётся owner-шаг (ключ + нативная сборка).

---

## B-56 ✅ 🔧 — нейромодерация: анти-anchoring промпта (галлюцинация категории) + фенсинг текста

- **Симптом (owner, живой тест):** зеркальное селфи в шортах+футболке, заявлена категория «верхняя одежда» → модель (Claude Sonnet 5) **выдумала «джинсовую куртку»**, чтобы совпасть с заявленной категорией, а это же **замаскировало** настоящее несовпадение категории.
- **Корень:** промпт открывался фразой «пользователь заявил к отдаче ОДНУ вещь категории '{hint}'» → классический **anchoring**: модель искала подтверждение заявленной категории вместо непредвзятой оценки. `{hint}` работал как «что ищем», а не как «с чем сверить».
- **Решение (prompt-engineer pass, HARD RULE #2 — skill `engineering-skills:senior-prompt-engineer`):**
  - **`_GEMINI_PROMPT` (общий Gemini+Anthropic) переписан на describe-first**: сначала шаг 1 «непредвзято опиши, что РЕАЛЬНО на фото» (новое поле `visible_summary`), и только потом `{hint}` **демотирован** до двух справочных полей (`items_matching_declared_category`, `category_consistent`) с явным «НЕ подстраивай описание под '{hint}' и НЕ придумывай вещь этой категории, если её нет». Убрано «заявил ОДНУ вещь» — оно ещё и биасило счёт к 1.
  - **`visible_summary`** добавлен ПЕРВЫМ полем схемы (`_GEMINI_SCHEMA` → авто-проброс в `_ANTHROPIC_TOOL` через `_anthropic_input_schema`); **optional** (не в `required` → не ломает fail-to-human). Форс-тул не даёт free-form reasoning до вызова, поэтому лидирующее поле + пошаговость = рычаг дебиаса. Пишется (усечённо) в `moderation_meta` — owner-facing дебаг-след «что увидел модератор» (не UI/цена, не фидбек в промпт → без sanitizer-границы).
  - **`_TEXT_PROMPT` (Haiku, текст объявления)** приведён к тому же injection-стандарту, что `_MATCH_PROMPT` рядом: текст пользователя фенсится как ДАННЫЕ между per-request nonce-маркерами (`_fence_user_text` + `secrets.token_hex`). Раньше `{title}`/`{description}` подставлялись сырыми рядом с осью безопасности (`prohibited`) — канал инъекции. Worst-case и раньше был лишь self-suppression текст-скрина (фото — первичный монотонный гейт), но консистентность бесплатна.
  - `_FOCUS_HINT` и `_MATCH_PROMPT` проверены скиллом — уже корректны (изолированы/nonce-фенсинг), не трогали.
- **Тесты:** обновлён `test_text_prompt_is_data_minimized` (фенс-маркеры). **266/266 зелёные, ruff + mypy чисто.** Offline-смок: промпты рендерятся, `{hint}`/`{focus}` резолвятся без утечки скобок, `visible_summary` лид схемы и optional.
- **Live-подтверждение (iOS-сим, 2026-07-06, реальный Claude Sonnet 5):** то же зеркальное селфи (item 38, футболка+шорты, заявлена SPORTSWEAR) → `visible_summary`=«Мужчина фотографирует себя перед зеркалом: светлая футболка с надписью, тёмные шорты, на фоне диван» (**ноль галлюцинаций** vs прежняя «джинсовая куртка»); `visible_item_count=2` с лейблами «Футболка»,«Шорты» (человек/зеркало/диван не посчитаны); модель НЕ подогнала категорию под hint (conf 0.55) и сама подняла `needs_review` → NEEDS_REVIEW (безопасно). Vision-call 10.5с. Открытый продуктовый нюанс (опция b, гейт PM): селфи с 2 надетыми вещами всегда падают на ручную проверку — можно дотюнить авто-фокус, когда заявленная категория совпала с одной надетой вещью.
- **Гейт:** формально нейромодерация → PM + license-engineer (HARD RULE #1). Вендор НЕ меняется (остаётся Claude), стоит owner-директива «без гейтов» на нейромодерацию (в `.env`) + альфа-риск-позиция → сделано по прямому «давай». Прогон через prompt-engineer скилл — выполнен (HARD RULE #2).
- **Стратегия (обсуждено с owner):** трансграничка на альфе принята → **не Ximilar и не self-host-франкенштейн**: уже работает зарубежная vision-LLM (Claude Sonnet 5), делающая счёт+категорию+состояние+дефекты+политику одним structured-call'ом. Ximilar/self-host — будущие рычаги (fashion-точность / ужесточение 152-ФЗ). Дешёвый рычаг цены: `neuro_model_id=gemini-flash-lite-latest` (≈30× дешевле, код уже поддерживает).
- **Класс:** 🔧 под-капотная правка качества модерации (fix галлюцинации + hardening). Без UI, без смены контракта наружу.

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
| B-13 | ✨ фича  | 🔧 в работе          | PM + ux + legal + license (D-37) + `impeccable`    |
| B-14 | ✨ фича  | ✅ готово            | `ux-researcher` (R-1..R-8) + `impeccable`          |
| B-15 | 🐞 баг   | ✅ готово            | —  (транспортный фикс)                             |
| B-16 | 🐞 баг   | ✅ готово            | — (контракт-дрейф + дореализация D-18)             |
| B-17 | ✨ фича  | ✅ готово            | `product-manager` + `business-analyst` (экономика) |
| B-18 | ✨ фича  | ✅ готово            | `ux-researcher` (D-39, 3 must-have) + `impeccable` |
| B-19 | ✨ фича  | ✅ готово            | PM + BA + ux + legal (D-40) + `impeccable`         |
| B-20 | 🎨 визуал| ✅ готово            | `impeccable`                                       |
| B-21 | 🎨 визуал| ✅ готово            | `impeccable`                                       |
| B-22 | ✨ фича  | ✅ готово            | PM + BA (D-41, экономика D-02)                     |
| B-23 | ✨ фича  | ✅ готово (Android)  | `mobile-design` (iOS — нельзя)                     |
| B-24 | ✨ фича  | ✅ готово            | PM + BA + ux (D-42) + `impeccable`/`mobile-design` |
| B-25 | 🔧 инфра | ✅ пайплайн готов    | `senior-devops` + `license-engineer` (notify)      |
| B-26 | 🎨 визуал| ✅ готово            | `ux-researcher` + `impeccable` + `senior-frontend` |
| B-27 | 🐞 баг   | ✅ готово            | `mobile-design` (safe-area, следствие B-23)        |
| B-28 | 🐞 баг   | ✅ готово            | — (правка текста плейсхолдера)                      |
| B-29 | 🐞 баг   | ✅ готово            | `mobile-design` (мультивыбор фото)                 |
| B-30 | 🐞 баг   | ✅ готово            | `product-manager` (полный, owner override → D-10a) |
| B-31 | 🎨 визуал| ✅ готово            | `impeccable` + `mobile-design`                     |
| B-32 | 🎨 визуал| ✅ готово            | `impeccable` (контраст: bg→primaryDeep+white)      |
| B-33 | 🎨 визуал| ✅ готово            | `impeccable` + `mobile-design` (Ionicons)          |
| B-34 | 🎨 визуал| ✅ готово            | `ux-researcher` (APPROVE) + `impeccable`           |
| B-35 | 🐞 баг   | ✅ готово            | `ux-researcher` + `product-manager` (APPROVE) + `impeccable` |
| B-36 | 🐞 баг   | ✅ готово            | `mobile-design` (iOS multiline auto-grow)          |
| B-37 | ✨ фича  | ✅ готово            | `ux-researcher` + `product-manager` (APPROVE)      |
| B-38 | 🐞 баг   | ✅ готово            | лёгкий (нейромодерация, owner «без гейтов»)        |
| B-39 | ✨ фича  | ✅ Phase 1 + ✅ Phase 2 (D-114) | `ux-researcher` + `product-manager` (APPROVE split) → P2: PM + BA + ux 2026-08-21 |
| B-40 | ✨ фича  | ✅ готово            | `product-manager` + `license-engineer` (owner «без гейтов») |
| B-41 | 🐞 баг   | ✅ готово            | лёгкий `mobile-design` (маска +7)                  |
| B-42 | 🐞 баг   | ✅ готово            | лёгкий `mobile-design` (resend + таймер)           |
| B-43 | 🎨 визуал| ✅ готово            | `impeccable` + `mobile-design` (лого-анимация)     |
| B-44 | 🎨 визуал| ✅ готово            | `impeccable` (контраст чипов → white)              |
| B-45 | 🎨 визуал| ✅ готово            | `ux-researcher` + `impeccable` (убрать чип города) |
| B-46 | ✨ фича  | ✅ готово            | `legal-advisor` + PM + `ux-researcher` + `license-engineer` (гео-ПД D-03, city-level) |
| B-47 | 🎨 визуал| ✅ готово            | `impeccable` + `mobile-design` (правый отступ сегмента) |
| B-48 | ✨ фича  | ✅ готово            | `mobile-design` (жесты/конфликты) + `ux-researcher` (свайп-переключение табов) |
| B-49 | 🎨 визуал| ✅ готово            | лёгкий `ux-researcher` (убрать лейбл «Надёжность») |
| B-50 | 🎨 визуал| ✅ готово            | `impeccable` (оптич. центровка шеврона «Сменить») |
| B-51 | 🎨 визуал| ✅ готово            | лёгкий `ux-researcher`/`technical-writer` («Поношенное»→«С историей») |
| B-52 | 🎨 визуал| ✅ готово            | лёгкий `ux-researcher`/`technical-writer` (hint «Хорошее») |
| B-53 | ✨ фича  | ✅ готово (гейты ✅ + adv-верификация)| `product-manager` + `ux-researcher` + `business-analyst` (мультивещь-реджект) |
| B-54 | ✨ эпик  | 📝 план готов (гейты ✅ → Phase 1a) | `product-manager` + `business-analyst` + `ux-researcher` + `impeccable` (ачивки) |
| B-55 | ✨ эпик  | ✅ готово (owner-шаг: MapKit-ключ + нативная сборка) | `legal` + `license` + PM + BA + `ux-researcher` + D-43 (Яндекс-разворот) |
| B-56 | 🔧 правка| ✅ готово            | `prompt-engineer` (HARD RULE #2) + нейромодерация owner «без гейтов» |
| B-57 | ✨ эпик  | ✅ готово (брейншторм-гейт) | delight-слой 13 фич: хаптик-грамматика (`lib/haptics.ts`, `moment` только на 2 пиках), дека-физика (детент+гистерезис/дыхание задней/undo-пружина #1-3), конец-деки→«Отдать» #23, live-вердикт модерации на «Готово» #12, тёплые именные вехи в сделке #38/#39/#32, жизнь баллов (резерв-🔒 #16 / одометр #15 / дефицит-пара #47), pull-to-refresh #25 — `impeccable`+`mobile-design` (HARD RULE #3) |
| B-58 | 🔧 инфра | ✅ готово            | WS Valkey pub/sub fanout (worker→client): `item:moderated` + таймауты сделок доходят **кросс-процессно** (был no-op — воркер и сокет в разных процессах); `send_to_user`→publish, web-subscriber→deliver, in-process fallback без Valkey (тесты зелёные). Вытащено из S8-дефера |
| B-59 | ✨ фича  | ✅ готово (гейт PM+BA+ux+legal, D-45) | публичный профиль участника #41 + opt-out `public_hidden`; anti-enum 404; whitelist без bio/phone/гео; 6 тестов |
| B-60 | 🔒 секьюр| ✅ готово (sprint-closure аудит) | favorites IDOR→404 (скрытая вещь не палится) · **geo re-key на per-(owner+snapped-location)** от триангуляции-усреднением — **правит инвертированное утверждение B-55** «per-item → без триангуляции» (было наоборот) · BUG-1 stale reason/meta при recovery-approve · M1/M2 отзыв гео-согласия + удаление аккаунта чистят точку на ACTIVE-вещах |
| B-61 | ✨ фича + 🔧 контракт | ✅ готово (греинлит B-57 + ux-gate + adv-review, D-47) | сигнатурные оверлеи #37 «Тебя выбрали» (роза, `deal:accepted`, Lottie→CTA чат) / #13 «Вещь дома +N» (зелень, `deal:completed`, одометр #15→CTA Give) — `haptics.moment` только тут; store очередь+session-dedupe+кап-3мин, native `<Modal>` поверх sheet'ов, `navigationRef`, AppState-gate, reduced-motion, first-name-only. **Adversarial-review (3 линзы→verify) поймал HIGH:** delta-инференс роли/суммы #13 ломался на конкурентных сеттлментах → `deal:completed` обогащён per-recipient `role`+`credit` (`_broadcast`/T6/T8, `DealActionView.credit`, +2 теста) + фиксы одометр-re-arm/pop-flash/celebrated-порядка. lottie-native → ребилд dev-client |
| B-62 | ✨ фича + 🔧 контракт | ✅ готово (license-gate + owner, D-48) | склонение имён в моментах/сделке (падежи): `pytrovich` (MIT, **не** petrovich-js/не `pip petrovich`) на бэке, склоняем при сохранении имени, `users.name_cases` JSONB {dat/gen/ins} + backfill-миграция `f7eb991d27cd`; пол — автоопределение, неоднозначные→именительный; `CounterpartyProfile += name_dative/genitive/instrumental`; `SignatureMomentHost` «Написать Ане»/«Договоритесь с Аней»/«у Лены» с фолбэком; **производные ПД → обнуляются при удалении аккаунта**. Полировка оверлея: высота Lottie 200 (убран зазор над фото) + `flex:1`-колонка (подпись не липнет к CTA). Бэк 295 тестов + mobile tsc/eslint зелёные; вживую на iOS-симе |
| B-63 | ✨ эпик  | ✅ готово (гейт PM+BA+ux, D-49) | **Анонсы офлайн-свопов** (admin-only — пивот от UGC-версии, снял ОРИ/149-ФЗ + UGC-модерацию + female-safety-риск): бэк `Event`+`EventSeen` (миграция `b8d3f0a91c47`, lifecycle DRAFT→PUBLISHED→ENDED(ARQ-воркер)/CANCELLED, `/events/active`(по городу, per-user `seen`)/`{id}`/`{id}/seen` + admin CRUD/publish/cancel + best-effort WS `event:*`); мобилка **ОТДЕЛЬНЫЙ** `EventAnnouncementHost` (НЕ механика signature-moment — `haptics.arrive()`, фото-first нейтральная подача, показ **1 раз/эвент** по server-`seen`, не AsyncStorage) + `EventBanner` (только лента, свой слот) + `EventDetailScreen` (маршрут-диплинк Яндекс.Карт через `Linking` + «в календарь»). Адрес точный (публичная площадка, БЕЗ D-43-обфускации). **Побочно починены 2 реальных бага:** (1) ручной city-picker (гео-денай D-17) ставил `district`, но НЕ `city` → city-таргет эвентов молча не доходил бы до этого кохорта → `PATCH /users/me` теперь ставит и `city`; (2) миграция enum double-create → `create_type=False`. 16 тестов (311 всего), вживую на iOS-симе |
| B-64 | ✨ эпик  | 🚧 бэк готов + каркас (страницы TODO), D-50 | **Admin CRM** `frontend-admin/` (Vue 3, отдельный проект): бэк `POST /admin/login` (shared-password, `hmac.compare_digest`, per-IP rate-limit, 12h-JWT для `ADMIN_USER_ID`) + `GET /admin/deals?status=DISPUTED` (список споров) + `GET /admin/deals/{id}` (детали+чат для resolve на evidence) — **8 тестов (319 всего)**, ruff/mypy зелёные. Фронт: каркас (Vite/TS/tokens/base) + data-слой (api-client bearer, auth/toast-стор, типы, events+moderation api) готовы; **страницы Login/Events(+Form)/Moderation/Deals(+Detail) + router/App.vue — доделать** (продолжение). Реюз `/admin/events*`+`/admin/moderation/*`+`/geo/cities`. Owner-choice: shared-password (не phone+SMS) + ручной lat/lon. Трейд-офф: нет пер-модераторного аудита (все действия = `ADMIN_USER_ID`) |

| B-67 | ✨ эпик  | ⬜ записано (отложено владельцем 2026-08-25) | **Тренд-осознанность подбора — делать ВМЕСТЕ с улучшением алгоритма ленты.** Ресёрч владельца: [trends-sources](research/trends-sources-2026-08-25.md). Связка не натянутая: слой 4 Sprint 11 персонализирует ленту **по группам**, то есть упирается ровно в тот предел, который D-118 пробил в гардеробе — и лечится тем же расширением `vision/detect` (цвет, силуэт), одним вызовом на обе задачи. Сам ресёрч ставит два гейта, которые мы не проходим: тренды сперва РУКАМИ (10-15 строк) для проверки гипотезы, порог входа ≥100 юзеров с профилем и ≥20 свайпов. Плюс его же caveat «тренд без вещей бесполезен» против нашего замера D-108 (медиана 2 вещи, 6 шкафов из 74) → **мода это следствие наполненного гардероба, а не замена ему**. Гейты: PM+BA+**legal** (фигура/рост/размер = ПД и новая цель) + license (Yandex Cloud) + ux |

| B-68 | 📝 запись | ✅ закрыто (заведено как баг, снято владельцем в тот же день) | **Кадры примерки остаются после ухода со своего фото — и это верно.** Заводил как баг: исходник удаляется, производные живут. Владелец возразил, что стирать чужой результат из-за смены настройки и было бы багом, и оказался прав: «Примерен» значит «примеряли», а не «на нынешней модели», и убрать кадр можно, удалив образ (`delete_look` стирает файл). Осталось настоящее и мельче: про сохранение кадров не сказано НИГДЕ — ни в инструкции, ни в согласии, ни в D-117. Кода не тронуто |
| B-69 | 🐞 баг + ✨ фича | ✅ починено 2026-08-26 | **Лукбук: два сорта карточки не сходились по высоте; оплаченная примерка доставалась только кнопкой «Примерить».** Владелец: «карточки разные» + «показывать примерку внутри образа» + «шмотки на манекене» + таскать/крутить/масштабировать вещи в конструкторе. Сорт карточки сведён к одному (вещи на croquis-манекене), высота плитки задана пропорцией сцены, кадр примерки уехал под переключатель «Раскладка · Примерка» над сценой, добавлен режим ручной раскладки с сохранением на сервере. Гейты PM + UX (оба REVISE → учтено) и impeccable. Решение: [D-119](DECISIONS.md#d-119). |

## B-65 🔒 Полный аудит QA + Security (2026-07-13) — 8 гейт-агентов, каждый файл

> Прогон по запросу владельца: «полное тестирование гейтами КУА и секьюрити, каждый файл, предметный список багов».
> 8 фоновых агентов (4× `security-reviewer` STRIDE/OWASP + 4× `tester` `senior-qa`), покрытие ~26k LOC файл-за-файлом.
> **Security gate: 0 CRITICAL / 0 HIGH → APPROVE.** Ядро экономики баллов чистое (advisory-lock + recompute-in-lock + idempotency-key; нет double-credit/double-release; poison-поля и точная гео не сериализуются).
> **QA gate: suite 374🟢 · ruff/mypy чисто · mobile tsc+eslint чисто · admin+landing build зелёные** — но всплыли **3 HIGH** (2 функц. + 1 retention/152-ФЗ), которые тесты не ловили.
> Итог: **3 HIGH · 19 MEDIUM · 26 LOW** (после дедупа: refresh-TOCTOU нашли SEC-1 и QA-2 → одна запись M3).
> Статус: ⬜ записано · ✅ исправлено (2026-07-13) · 🔧 owner/deploy-action (код-часть сделана, действие за владельцем) · ⏸ осознанно отложено (обоснование в «Итоге» ниже).
>
> **ИТОГ ФИКСОВ 2026-07-13/14:** все **3 HIGH ✅**; **17/19 MEDIUM ✅** (M7/M8 = owner-action 🔧); **23/26 LOW ✅** (L6/L7/L26 🔧 owner/deploy). **L1 + L3 добиты 2026-07-14** (L3 — через HARD RULE #1 гейт PM+legal). Backend **383 теста зелёные** (+9 новых регресс/coverage), ruff+mypy чисто · mobile tsc+eslint чисто · admin+landing build зелёные. Детали и остаток — в блоке «Итог» после таблиц.

### HIGH
| ID | Файл | Суть | Фикс | Статус |
|----|------|------|------|--------|
| QS-H1 | `mobile/.../feed/FeedScreen.tsx:139-157` | Разрешение гео на 1-м запуске резолвит город, но не рефетчит ленту (`district` не в deps `load`) → новый юзер видит «в городе тихо» при непустом городе (главный activation-путь) | `load()` после `setDistrict` в `onAllowGeo` | ✅ |
| QS-H2 | `services/feed_ranking.py:35-65` + `api/items.py:439-458` | Explore-карточки имеют `feed_score < cursor` → keyset следующей страницы выбирает их снова → дубль в свайп-деке | нести shown-explore id в курсоре (Valkey-сет на сессию) + регресс-тест на пустое пересечение | ✅ |
| QS-H3 | `services/deal_service.py:358` vs `workers/retention.py:79` | Спор, решённый в пользу отдающего: deal COMPLETED с `receiver_confirmed_at=NULL` И `cancelled_at=NULL` → `purge_chats` не матчит → чат-транскрипт спора не удаляется (152-ФЗ) | проставить purge-якорь в admin-giver ветке + тест | ✅ |

### MEDIUM
| ID | Файл | Суть | Статус |
|----|------|------|--------|
| QS-M1 | `api/*.py` + `main.py:57-65` | per-IP лимиты доверяют `request.client.host` без trusted-proxy → за прокси все бакеты схлопываются (self-DoS) | ✅ |
| QS-M2 | `api/auth.py:36-39` | `/auth/request-code` без per-IP лимита → SMS-pumping чужих номеров | ✅ |
| QS-M3 | `services/auth_service.py:107-122` | Ротация refresh — TOCTOU (`exists`+`set` не атомарны) → гонка обходит theft-детект *(дедуп SEC-1+QA-2)* | ✅ |
| QS-M4 | `core/config.py:36` | SMS-код 4 цифры — единственный фактор; переезжает в прод молча | ✅ |
| QS-M5 | `api/admin.py:161` | `hmac.compare_digest(str,str)` бросает `TypeError` на не-ASCII → 500 / лок-аут при кириллице в пароле | ✅ |
| QS-M6 | `services/tryon.py:131-135` | Фетч `output_url` от провайдера без allowlist → SSRF-sink | ✅ |
| QS-M7 | `mobile/eas.json:19` | MapKit-ключ захардкожен в git-tracked файле | 🔧 |
| QS-M8 | `mobile/app.json:13-18,82` | OTA включён без code signing → компрометация хоста = произвольный JS | 🔧 |
| QS-M9 | `mobile/.../ws/socket.ts:22` | WS access-токен в query string → в логах прокси/uvicorn | ✅ |
| QS-M10 | `frontend-admin/.../stores/auth.ts:8-31` | Admin-JWT в localStorage, `logout()` не ревокает на сервере (жив 12ч) | ✅ |
| QS-M11 | `frontend-landing/.../lib/apk.ts:7` | APK-раздача без checksum/fingerprint | ✅ |
| QS-M12 | `services/item_service.py:147-159` | Ре-валидация размера в `resubmit_item` не покрыта тестом (3 ветки мертвы) | ✅ |
| QS-M13 | `services/points_service.py:64-79` | `get_balance_detail` показывает `held=0` во время DISPUTED, хотя HOLD заморожен | ✅ |
| QS-M14 | `services/deal_service.py:144-148` | DB-backstop гонки `request()` (`uq_deal_live_item`) недостижим в тестах | ✅ |
| QS-M15 | `workers/retention.py:38` | Исключение CHARITY_PENDING из чистки корректно, но не покрыто тестом | ✅ |
| QS-M16 | `mobile/.../feed/FeedScreen.tsx:77-94,164-185` | `load`/`loadMore` без generation-guard → устаревший `loadMore` портит курсор | ✅ |
| QS-M17 | `frontend-admin/.../stores/auth.ts:35` + `App.vue` | 401 в середине сессии → CRM без хрома и без редиректа (тупик) | ✅ |
| QS-M18 | `frontend-admin/.../EventFormPage.vue:65,69-74` | Пустые lat/lon уходят как 0,0 (`Number('')===0`) → пин в океане | ✅ |
| QS-M19 | `frontend-admin/.../ModerationPage.vue:26-41` | Достижимы только первые 30 в очереди, потом ложное «пусто» | ✅ |

### LOW
| ID | Файл | Суть | Статус |
|----|------|------|--------|
| QS-L1 | `core/security.py:22-34` | access-токены неревокабельны до expiry (принятый трейд-офф) | ✅ |
| QS-L2 | `main.py:57-65` | нет `TrustedHostMiddleware` | ✅ |
| QS-L3 | `services/auth_service.py:59-77` | `/auth/verify` выдаёт токены soft-deleted аккаунту | ✅ |
| QS-L4 | `schemas/admin.py:14` | admin-login `password` без `max_length` | ✅ |
| QS-L5 | `api/ws.py:24-35` | WS-handshake не перепроверяет `deleted_at`/`banned_until` | ✅ |
| QS-L6 | `mobile/eas.json:12` | RF-ПД через US-CDN Cloudflare (owner-accepted alpha risk) | 🔧 |
| QS-L7 | `*/api/client.ts` | дефолт `http://localhost:8000` при пустом env | 🔧 |
| QS-L8 | `services/deal_service.py:557,603-611` | lock-order inversion `cancel` vs `cascade_delete_item` → редкий deadlock | ✅ |
| QS-L9 | `api/items.py:70-82` | `resubmits_left`/`suggested_group`/`rejected_reason_code` утекают не-владельцу на `GET /items/{id}` | ✅ |
| QS-L10 | `api/items.py:367-370` | нет cap на длину repeated query-массивов фильтра ленты | ✅ |
| QS-L11 | `services/points_service.py:92` | `allow_negative` — мёртвый непокрытый escape-hatch | ✅ |
| QS-L12 | `services/deal_service.py:337-384` | cross-outcome replay `admin_resolve` не тестируется | ✅ |
| QS-L13 | `api/items.py:574-588` | `respond_handoff(remove)` чистит флаг и cascade в разных транзакциях | ✅ |
| QS-L14 | `services/deal_service.py:270-271` | cross-deal rating recompute — теор. deadlock на users-строках | ✅ |
| QS-L15 | `services/event_service.py:98-105` | `update_event` меняет `city` у PUBLISHED без re-scope/нотификации | ✅ |
| QS-L16 | `services/sms_service.py:87-89` | SMS daily-cap теряет TTL при краше между INCR/EXPIRE | ✅ |
| QS-L17 | `workers/moderation.py:88-104` | `sweep_stuck_pending` без status-recheck под локом → редкий lost-update | ✅ |
| QS-L18 | `mobile/App.tsx:51-68` | нет top-level ErrorBoundary → render-throw роняет весь app | ✅ |
| QS-L19 | `mobile/.../feed/InsufficientSheet.tsx` | мёртвый компонент (после D-18 свайп бесплатный) | ✅ |
| QS-L20 | `mobile/.../store/signatureMoment.ts:15` | устаревший комментарий противоречит верной реализации (credit из WS-payload) | ✅ |
| QS-L21 | `frontend-landing/.../SwipeCard.vue` | мёртвый компонент с несовпадающими пропсами | ✅ |
| QS-L22 | `frontend-admin/.../ModerationPage.vue:50` | approve не даёт сменить категорию (бэк `ManualApproveIn.category_id` умеет) | ✅ |
| QS-L23 | `frontend-admin/.../DealDetailPage.vue:60-101` + `EventFormPage.vue:37-55` | пустое тело при ошибке фетча | ✅ |
| QS-L24 | `frontend-admin/.../EventFormPage.vue:75,83` | пускает прошлый `starts_at`; нельзя очистить description/cover | ✅ |
| QS-L25 | `*/lib/api.ts`,`apk.ts` | deploy-env фолбэки (`APK_URL='#'` делает кнопку инертной без сигнала) | ✅ |
| QS-L26 | `frontend-landing/.../data/items.ts:14-15` + `SafetySection.vue:4-5` | hero/safety-картинки с внешнего Unsplash CDN (RF-надёжность + 152-ФЗ) | 🔧 |

**Подтверждено чистым (не баг):** атомарность/идемпотентность баллов · poison-поля не сериализуются · точная `lat/lon` Item обфусцируется · `/admin/*` за `ModeratorUser` (кроме `/login`) · EXIF/GPS-strip + pixel-bomb guard · moderation демоут-only + идемпотентен · event-геймашина без обратных переходов + anti-enum 404 · `CHARITY_PENDING` исключён из purge-терминалов · markdown без `v-html`/`dangerouslySetInnerHTML` · dev-бэкдоры `__DEV__`-гейтед, в prod-бандле отсутствуют · refresh в SecureStore, access — in-memory.

### Итог фиксов B-65 (2026-07-13)

**Что сделано в коде (44/48):**
- **HIGH (3/3):** H1 — гео-грант рефетчит ленту (`load()` после `setDistrict`); H2 — explore-дедуп через short-TTL Valkey-сет `feed:shown_explore:{uid}` + регресс-тест; H3 — `purge_chats` coalesce'ит `disputed_at` (admin-giver COMPLETED больше не «бессмертный» чат) + тест.
- **MEDIUM:** M1 (proxy-aware `client_ip` + `trust_proxy_headers`), M2 (`/auth/request-code` per-IP), M3 (refresh TOCTOU → атомарный `SET NX`), M4 (SMS-код 6 цифр + prod-guard), M5 (`hmac.compare_digest` на bytes), M6 (tryon SSRF-allowlist), M9 (WS-токен в `Sec-WebSocket-Protocol`), M10 (admin-logout ревокация jti + тест), M11 (SHA-256 fingerprint на лендинге), M12/M14/M15 (тесты), M13 (`held` учитывает DISPUTED), M16 (feed generation-guard), M17 (401-редирект в CRM), M18 (lat/lon 0,0 → валидация), M19 (рефетч очереди модерации).
- **LOW:** L2 (TrustedHost), L4 (admin-pwd max_length), L5 (WS revalidate deleted/banned), L8 (cancel Item-first lock-order), L9 (owner-workflow поля скрыты от чужих), L10 (cap фильтр-массивов), L11 (мёртвый `allow_negative` удалён), L12 (admin_resolve cross-outcome тест), L13 (`respond_handoff` держит оффер до cascade), L14 (rating recompute стабильный порядок), L15 (`update_event` блок смены city у PUBLISHED), L16 (SMS TTL atomic), L17 (`sweep_stuck_pending` FOR UPDATE), L18 (mobile ErrorBoundary), L19/L21 (мёртвый код удалён), L20 (комментарий), L22 (approve-смена категории в CRM), L23 (error-стейты CRM), L24 (past-date guard), L25 (инертная кнопка → disabled).

**Остаток — действие за владельцем/деплоем (не код):**
| ID | Что нужно сделать | Триггер |
|----|-------------------|---------|
| M7 🔧 | Ротировать MapKit-ключ, вынести из `eas.json` в EAS secret (ключ уже в git-истории) | до публичной сборки |
| M8 🔧 | Сгенерировать `expo-updates` code-signing серт + подписывать OTA-манифесты | до перевода OTA-URL на живой хост |
| M1 (deploy) | В prod выставить `TRUST_PROXY_HEADERS=true` + прокси должен слать `X-Forwarded-For` (Caddy/nginx — по умолчанию) | prod-деплой |
| M9 (smoke) | Дымовой тест WS-хендшейка на реальном устройстве (subprotocol-путь; query остаётся compat-фолбэком в бэке — откат = 1 строка `socket.ts`) | перед релизом мобилы |
| M11 / L25 | Выставить `VITE_APK_URL` (включает кнопку) + `VITE_APK_SHA256` (показывает fingerprint) на деплое лендинга | публикация APK |
| L6 🔧 | Терминировать RF-ПД на RF-резидент-ingress (Timeweb) вместо US-CDN Cloudflare | до масштаба (owner-accepted alpha risk) |
| L7 🔧 | Fail-fast сборки при пустом `EXPO_PUBLIC_API_URL`/`VITE_API_BASE` в prod | deploy-чеклист |
| L26 🔧 | Self-host hero/safety-картинки лендинга (сейчас Unsplash CDN) | owner-решение (надёжность + 152-ФЗ) |

### L1 + L3 — добиты 2026-07-14 (были ⏸)

**L1 ✅ — access-токены ревокабельны.** `create_access_token` теперь несёт `tv` (=`User.token_version`); `get_current_user` (`decode_access_claims`) отвергает access с устаревшим `tv` до его 30-мин TTL → `bump_token_version` (logout-all / реакция на кражу) убивает и refresh, И access. `tv` отсутствует у admin-CRM-токенов (ревокация через M10 jti-denylist) и легаси → проверка для них пропускается (обратная совместимость, дефолт `token_version=0`). +1 тест (`test_access_token_revoked_by_token_version_bump`).

**L3 ✅ — реактивация soft-deleted аккаунта (HARD RULE #1 gate пройден).**
- **Гейт:** `product-manager` → **Reactivate** (не терять returning-юзеров ради supply-метрики; бонус идемпотентен). `legal-advisor` → **PROCEED-WITH-SAFEGUARDS**, не блокер, с жёсткими условиями.
- **Реализация (все safeguards легала):** (1) **forced fresh re-consent** — `delete_account` теперь обнуляет `consent_given_at`+`consent_version` → после реактивации `consent_required=True` → ConsentGate требует свежее согласие (ст.9); (2) **никакой тихой реактивации** — `/auth/verify` для удалённого аккаунта НЕ выдаёт токены, а возвращает `reactivation_required` + одноразовый тикет; мобилка показывает явный `Alert` «Восстановить аккаунт?»; (3) новый **`POST /auth/reactivate`** (GETDEL тикета, single-use) чистит `deleted_at`, минтит токены; (4) **аудит** — анонимный funnel-эвент `account_reactivated` + per-user след = вынужденная re-consent `UserConsent`-строка; (5) **erasure honored** — не подтвердил → воркер продолжает по графику; (6) после 30 дней телефон уже HMAC'нут → матча нет → создаётся свежий аккаунт (D-32, само собой). +1 тест (полный флоу: prompt-без-токенов → confirm → tokens+forced-consent → single-use → бонус не переначислен).
- **Owner-follow-up (не блокеры):** формулировка в ToS/Политику про 30-дневное окно восстановления (текст legal готов, вставить владельцу); опц. полировка `Alert` → брендовый `ConfirmSheet` (impeccable) — функционально эквивалентно.

### iOS-альфа на живом iPhone — 2026-07-15 (первый запуск dev-client, свободная подпись)

**M-iOS-1 ✅ — кнопка входа под клавиатурой.** Android ужимает экран сам (adjustResize), iOS — нет. PhoneScreen/CodeScreen обёрнуты в `KeyboardAvoidingView` (padding, iOS-only); формы/списки с инпутами (Upload, CategoryPicker ×3, MyItems FlatList с инпутом уточнения в карточке) получили `automaticallyAdjustKeyboardInsets`. Чат (KAV+offset) и EditFieldSheet (`keyboardBehavior="interactive"`) уже были корректны.

**M-iOS-2 ✅ — try-on «Нужен JPEG или PNG».** iOS-галерея отдаёт HEIC; бэк (Pillow, `services/images.py`) принимает только JPEG/PNG. Оба try-on-шита (лента + избранное) слали `asset.uri` сырьём с подписью `image/jpeg`. Вынесен общий `assetToJpegFile()` в `lib/pickItemPhotos.ts` (ImageManipulator → JPEG 0.85, resize >1600) — теперь все 4 фото-пути (вещи, ресабмит, аватар-кроп, try-on ×2) нормализуются на клиенте. Бэк не трогали (pillow-heif не нужен ради собственного клиента).

**M-iOS-3 ✅ — случайный пустой экран Профиля при возврате на таб.** Известный баг: таб-`animation` ('shift'/'fade') + отсоединение неактивных сцен → сцена не ре-аттачится (react-native-screens#3550, react-navigation#12755; чаще на сложных экранах). Фикс: `detachInactiveScreens={false}` на Tab.Navigator — 5 сцен остаются в памяти (приемлемо), анимация сохранена. Если RNS≥4.26.1 привезёт настоящий фикс — прод-откат прописан в комменте.

**Инфра той же сессии:** `api.swapswap.ru` отдавал TRAEFIK DEFAULT CERT (домен не был прописан в Coolify) → iOS SSL-ошибка на входе; owner передеплоил с доменом, LE-серт валиден, /health 200. ⚠️ `api.baliconnect.xyz` при этом отвалился (503) — старые розданные APK мертвы, пока owner не вернёт оба домена или не раздаст новый APK.

**M-iOS-4 ✅ — пикер категорий «забывает» выбор при повторном открытии.** `onShow` сбрасывал состояние в дефолтный список групп; checkmark выбранной категории виден только внутри её группы. Теперь повторное открытие с выбором заходит сразу в группу выбранной категории (явный `scrollToGroup` D-44-recovery — приоритетнее).

**OPS-D52 ⚠️ — на проде пропал выбор/фильтр размера (все платформы).** Не мобильный баг: в прод-БД все 41 категории с `size_scale=NULL` — `python -m app.seed` (идемпотентный upsert, проставляет шкалы) не перезапускали после деплоя D-52; мобилка честно прячет размер без шкалы. Owner-fix: выполнить сид в терминале backend-контейнера + дописать `&& python -m app.seed` в Pre-deploy команду Coolify (рядом с `alembic upgrade head`), чтобы каталог не дрейфовал от кода никогда.

**M-iOS-5 ✅ — D-54-попап «Вещь как на фото?» был системным Alert без выхода.** Заменён на брендовую шторку `ConditionConfirmSheet` (грамматика ConfirmSheet: заголовок + два действия — «Да, всё ок» primary / «Хуже, чем на фото» ghost). Закрывается свайпом/тапом по фону — закрытие = выбор не сделан, `receiverConfirm` НЕ отправляется («как будто не нажимал Я забрала», owner).

**M-iOS-6 ✅ — список сделок не обновлялся в реальном времени (2 бага, один корень).** Чип «N новых» и тосты живут на WS, а сам список грузился только на фокусе экрана: `deal:requested` (гивер видел чип при пустом списке) и `deal:accepted` (получатель видел анимацию «тебя выбрали», но строка не переходила в «Договорились») не проходят через чат-бридж, на который подписан список. Фикс: бамп-сигнал `useDeals.listRefreshAt` (зеркало useFavoritesSignal) — WS-хендлер бампает на requested/accepted/declined, FavoritesScreen подписан → loadDeals().

**OPS-MIGRATE ⚠️→✅ — прод-500 на login/refresh: код уехал вперёд базы.** Владелец запушил D-56/57, Coolify передеплоил; Pre-deployment command (`alembic upgrade head && python -m app.seed`) отработал, но **в СТАРОМ контейнере** — так устроен Coolify pre-deploy: старый образ не содержит новых файлов миграций → alembic сказал «уже head», сид старого кода заполнил size_scale (что маскировало проблему), а новый код упал на `users.tryon_used does not exist` (ORM просит колонку D-57). Постоянный фикс: миграции+сид перенесены в старт API-контейнера (`backend/docker/start-api.sh`, CMD Dockerfile) — код и схема атомарно одной версии; worker мигратором не является (нет гонки); Pre-deployment command в Coolify после этого убрать. Разовый фикс инцидента: `alembic upgrade head` в терминале НОВОГО контейнера.

## 2026-08-18 — разбор суточного дампа логов прода

Выгружены логи за 24 часа (18 864 записи: backend 6817, worker 11471, postgres 576), разобраны,
починено семь вещей. Postgres чист — только чекпоинты.

### Половина публикаций вещей падала, и причина не сохранялась нигде

`POST /items` за сутки: 20 успешных против 19 отказов 422. Двое не смогли загрузить ни одной
вещи и ушли — один после **одиннадцати** попыток подряд за семь минут, между которыми ходил в
«Мои вещи», трижды правил профиль и грузил аватар, пытаясь понять, что не так.

Причины в логах не было вообще: `core/errors.py` писал доменные ошибки только при status ≥ 500
(4xx считались «пользовательским шумом»), а обработчик `RequestValidationError` не писал ничего.

Теперь 4xx пишутся на INFO, а валидация — с именами полей и типами ошибок. **Без значений**:
через эти ручки ходят телефон, имя и текст объявления, а pydantic охотно кладёт значение поля в
`msg`/`input`. Тест на утечку — `tests/test_error_logging.py`.

### Выгрузка логов по сервису не работала на проде

`?service=backend|worker|landing` отдавали ПУСТОЙ файл с кодом 200 — худший вид поломки: похоже
на «логов нет», а не на «спросили не то». Coolify пишет в метку Loki ID контейнера
(`dfk3s7x1t86ed3xdc0x4p8fi`), совпасть с ожидаемым именем оно не могло в принципе; из всего
документированного списка работал только `postgres`.

Заведена `GET /admin/logs/services` — какие метки реально есть за период. Сам дамп теперь ищет
по подстроке, а не по точному равенству. Из докстринга убран список имён, которого нет.

### Мусорные номера уезжали на платный шлюз, ответ 502

Семь отказов Sigma «recipient is not a proper mobile number» — все с двух IP-сканеров, живых
пользователей за ними нет. Каждый зонд стоил исходящего вызова платного провайдера, а 502
показывал мониторингу «провайдер лежит» там, где лежал не он.

Добавлен `SmsUnroutablePhone` (400) и проверка «российский мобильный» ДО сетевого вызова. Общий
`_PHONE_RE` намеренно остался шире: он нормализует ввод, а маршрутизируемость — свойство
конкретного провайдера.

### Половина лога воркера — минутный пульс, и каждая строка задвоена

5669 строк из 11 471 (49%) — `cron:worker_heartbeat`, крон, который по определению ничего не
делает. Сам пульс обязателен (инцидент 09.08: два часа краш-петли при зелёном мониторе), а вот
сообщения о нём — нет. Плюс arq ставил СВОЙ хендлер и одновременно пропагировал запись в
корневой, поэтому каждое событие писалось дважды в двух форматах.

Строки пульса гасятся фильтром по имени задачи (у остальных кронов старт и результат — их
единственный след), хендлер arq снят в пользу нашего: у нашего есть уровень, имя логгера и
фильтр маскировки секретов, которого у arq'шного нет.

### Аналитика молча теряла экраны

Дропались `unknown_screen (BlockedUsers)` и `(Feedback)`. Чинить по найденным именам было бы
бессмысленно: экран приходит АВТОМАТИЧЕСКИ из имени роута, значит список обязан покрывать всю
навигацию. Добрано по `RootNavigator` — включая `Splash`, `Phone` и `Code`, а это самая дорогая
пропажа: без них не видно, где сыплется воронка регистрации, на вводе номера или кода.

Список разъезжался уже трижды (D-66, 09.08, 18.08), поэтому заведён тест, который читает сам
навигатор, а не копию списка.

### Мелочь

`pytrovich` (склонение имён) печатал на DEBUG по 4–6 строк на каждое имя — в проде это чужие
имена в логе, который выдаётся наружу ручкой дампа. Опущен до WARNING.

### Что НЕ починено кодом

- **Sigma лежала 30 секунд** (12:16:44–12:17:14, 8 отказов). Внешнее.
- **Телеграм-фолбэк шатается**: 23 отказа health-пробы за сутки в 16 часах из 24 и два реальных
  провала отправки. Оба канала кода сейчас ненадёжны — стоит смотреть отдельно.
- **Провал access-логов в 12-м часу**: 13 строк против 236–632 в соседних. Восемь запросов
  залогированы приложением, но access-строк у них нет. Похоже на потерю в promtail/Loki —
  инфраструктура, не код.

### Вордмарк схлопывался в несколько пикселей (2026-08-18)

`SwapLogo` на экране ввода кода рисовался нечитаемыми крапинками, при том что компонент общий с
экраном номера, где он был нормального размера. Причина — `adjustsFontSizeToFit`: проверено
экспериментом на симуляторе (выключил — логотип верен, вернул — снова схлопнут).

Кегль теперь считается от ширины окна по замеренному отношению ширины слова к кеглю (3.75 em,
снято с рендера), а не отдаётся iOS. Защита от обрезки на узких экранах сохранена, но стала
детерминированной: результат зависит только от ширины окна, поэтому оба экрана входа рисуют
вордмарк одинаково по построению.

Там же: `alignSelf: 'center'` центрирует БОКС, а не текст в нём — длинная строка ретрай-ссылки
распирала Pressable во всю ширину и выключалась влево. Добавлены `textAlign: 'center'` и
тап-таргет 44pt.


### Пять правок по фидбэку с офлайн-теста (2026-08-22)

Владелец сходил на встречу культорга и принёс наблюдения живых пользовательниц. Пять пунктов
оказались тремя разными болезнями, и две из них были не там, где выглядели.

**1. «Выбрала Казань — приложение крутит лоадер и ничего не происходит».**
Корень — не в шторке городов. `api()` в [client.ts](../mobile/src/api/client.ts) была
единственной из трёх обёрток **без потолка ожидания**: соседние `postNoAuth` и `apiForm` таймаут
имеют, и в их комментариях прямо написано, зачем («висит до сдачи ОС — вечная загрузка»). На
«полуживой» сети — TCP открылся, ответа нет — RN-овский fetch висит минутами (Android OkHttp
настроен с нулевыми таймаутами). Через `api()` ходит почти всё приложение, поэтому одна
недостающая строка давала вечный спиннер на любом экране.
Починено: `AbortController` + 15 с (тот же потолок, что у `postNoAuth`), единый маппинг
транспортных отказов в `ApiClientError` со `status = 0`, свой потолок 30 с для кассы, где сервер
синхронно ходит в ЮKassa. Заодно `postNoAuth` перестал выпускать наружу сырой
`TypeError: Network request failed` — вызывающие разбирают ошибку по `.code`, и необёрнутая
транспортная ошибка проходила мимо всех веток обработки.
Второй слой той же жалобы — пустой `catch {}` в [GeoPicker.tsx](../mobile/src/components/feed/GeoPicker.tsx):
даже когда запрос честно падал, шторка молча оставалась стоять. Теперь отказ говорит словами, а
не загрузившийся список городов даёт «Повторить» вместо пустоты.

**2. «Повесить плашку, что нет инета — юзеры не понимают, почему профиль пустой».**
Плашка сделана без NetInfo: он нативный модуль (потребовал бы новой сборки и ревью в сторе), а
главное — отвечает не на тот вопрос. Нам важно «доходят ли наши запросы», а не «есть ли Wi-Fi»:
кафейный captive portal и VPN-чёрная дыра для NetInfo выглядят честным онлайном. Сигнал берётся
из исходов собственных запросов ([connectivity.ts](../mobile/src/store/connectivity.ts)).
Показ асимметричный — с задержкой 800 мс (иначе мигает в лифте), снятие мгновенное по первому
успеху. Пока плашка висит, стор сам ходит на `/health` с растущим интервалом: без этого связь
могла вернуться, а плашка остаться, потому что на сломанном экране больше некому сходить в сеть.
Чип **не тапается** — глобальное «Повторить» не знает, что перезагружать; повтор принадлежит
экрану. Гейты (`ux-researcher`, `impeccable`) разошлись по форме, взята версия `impeccable`: чип
обнимает контент, а не тянется во всю ширину, иначе он читается третьим тостом в той же полосе.
Тост и обучающая подсказка уезжают под него — верхняя полоса теперь имеет хозяина (шкала `z` в
[theme.ts](../mobile/src/theme.ts), её в мобильном зеркале не было, хотя в DESIGN.md она есть).

**Плашка не заменяет починку экранов**, поэтому в том же заходе убраны ложные пустоты, которые
и породили жалобу: лента писала «В твоём городе пока тихо» при мёртвой сети (ложь про главную
метрику продукта), «Моя одежда» — «Пока нет вещей», а баланс в профиле показывал **бесконечно
пульсирующий скелетон**: `Skeleton` в RN — вечный `Animated.loop`, он не умеет закончиться сам,
и всякое место, где он привязан к `null` без ветки ошибки, — потенциально вечная пульсация.
Отказ теперь показывает прочерк и «Повторить». Эталон брался из `WardrobeScreen` — единственного
экрана, где это уже было сделано честно.

**3. «Точка на карте не двигается, когда выкладывает шмотку».**
Гипотеза «жесты не доходят до нативной карты» **опровергнута**: глушатся только поворот и наклон,
пан и пинч включены, `pinWrap` — `pointerEvents="none"`. Настоящих причин четыре, и они
складываются в одну фразу:
- **Прицел стоял не там, куда смотрят.** Булавка центрировалась по экрану, а нижняя карточка
  закрывает ~225dp. Человек целился примерно на 90dp ниже, чем чувствовал глазом. Теперь и карта,
  и булавка центрируются по видимой полосе (карта поднята на замеренную высоту карточки), поэтому
  геометрический центр камеры совпадает с оптическим центром того, что видно.
- **GPS отменял жест.** Асинхронный фикс координат прилетал через 5–20 с и телепортировал камеру
  (`setCenter` без длительности), безусловно затирая уже сохранённую булавку. Отменяется первым
  же жестом (`reason === 'GESTURES'`), не трогает сохранённую точку (`pinned`), летит плавно.
- **Единственный движущийся объект прятался ровно на время жеста** — гео-круг снимался на драге.
  На зуме 14.5 тайлы малоконтрастны, и круг был единственной заметной меткой: убрав её, мы гасили
  всю обратную связь именно тогда, когда она нужна. Заменён на экранный круг того же радиуса —
  он прибит к экрану вместе с булавкой и отстать не может.
- **«Карта не загрузилась» было неотличимо от поломки** — серая заливка с булавкой и ноль
  объяснений (`onMapLoaded` в спеке либы есть, но не использовался нигде). Теперь есть ожидание,
  честный отказ с «Повторить», и «Готово» заблокирована, пока карта не готова.
Плюс убран молчаливый дефолт «Москва»: без города карта больше не открывается — поднимается
выбор города. Решение принимает экран, который знает контекст, а не карта.
Добавлен тап по карте (везёт камеру, не ставит точку — источник правды остаётся один) и хаптика
на устаканивании.

**4. «Лендинг грузится очень долго на медленном инете».**
Гипотезы про gzip и кэш **опровергнуты замерами по проду**: `content-encoding: gzip` стоит,
`Cache-Control: immutable` стоит. Вес по проводу: наш JS 68 КБ + CSS 16 КБ; шрифты 142 КБ;
фото герой-ленты **379 КБ**; сторонние счётчики **130 КБ** (одна Яндекс.Метрика — 111 КБ, больше
всего нашего бандла). Всё это уходило в сеть одной конкурирующей волной.
Сделано: кадры ленты 640/q80 → 480/q62 (379 → 213 КБ; карточка рендерится в ~244 CSS px, так что
480 — двукратный запас), фото секции самовывоза 1200/q80 → 800/q62 (118 → 57 КБ), `preconnect` к
CDN фото, счётчики отложены до первой отрисовки. Очередь событий счётчиков сохранена —
`_tmr.push` и `ym(init)` работают инлайн как раньше, откладывается только загрузка тега; **размен
честный: визиты короче ~3.5 с могут не досчитаться**, и это стоит держать в голове, глядя на
статистику отказов. Вернуть прежнее поведение — вызвать `boot()` сразу.
Отдельно: до этой правки первые ~5 секунд экран был просто пуст (`#app` пустой, а сплэш —
компонент Vue, он появляется только после бандла). Теперь загрузочный кадр стоит прямо в
разметке и виден, как только доехал HTML.

**5. «Шрифт лоадера на лендинге не тот на медленном инете».**
Сплэш держал вордмарк спрятанным, пока не загрузится Unbounded, со страховочным таймером 1200 мс
— на медленной сети шрифт не успевал, и слово рисовалось системным. Хуже: `preload` шрифта
**создавался в JavaScript**, то есть запрос за ним уходил только после того, как скачался и
выполнился весь бандл — позже, чем тот же шрифт запрашивает CSS. Слово «preload» там ничего не
значило, но создавало видимость решения.
Починено сабсетом Unbounded 800 ровно из четырёх глифов — `S`, `W`, `A`, `P`, **868 байт**,
base64 прямо в `<head>`. Ноль сетевых запросов, верный шрифт на первом кадре, на любой сети.
Гейт `ready` и таймер выброшены за ненадобностью. Рецепт пересборки —
[frontend-landing/tools/README.md](../frontend-landing/tools/README.md).
Заодно выдержка сплэша стала адаптивной: успели быстро — играем бренд-момент целиком, ждали долго
— сразу к делу. 2.8 секунды церемонии поверх пятисекундного ожидания — уже не бренд-момент.

**Шрифты не трогаем — решение владельца 2026-08-22: «если меняет вид текста, то ничего менять не
надо».** Оставлены 142 КБ, и это теперь самая тяжёлая вещь на странице. Что проверено, чтобы это
не пересчитывали заново:

- **Вариативные шрифты не помогают.** `@fontsource-variable/{unbounded,golos-text}` дают ровно те
  же 142 КБ: они несут всю ось 200–900. По Unbounded вариант даже ХУЖЕ статики (82 КБ против 69),
  потому что статикой мы берём два начертания, а осью — все.
- **Выбросить начертания** (Golos 500 — 10 применений, ~19 КБ; Unbounded 700 — 5 мест, ~34 КБ) —
  это правка типографики, а не перформанса: под нож идут шапка, подвал, бегущая строка, номера
  шагов установки и заголовки FAQ. Отклонено владельцем.
- **Сабсет латиницы по используемым символам — ловушка, не экономия.** Латинские файлы весят 89 КБ
  из 142, и обрезка их до печатного ASCII давала бы −42 КБ. Но кириллический сабсет @fontsource
  покрывает только `U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116` — то есть **«ёлочки», тире и
  многоточие приходят из ЛАТИНСКОГО файла**. Обрезка по ASCII молча уронила бы их в системный
  шрифт на каждой странице русского текста. Безопасный диапазон (весь Latin-1 + общая пунктуация)
  экономит всего 13 КБ — не стоит ни шага сборки, ни новой поверхности для тихой поломки.

**Тесты.** `api/client.ts` не был покрыт вовсе. Добавлены регрессии на потолок ожидания, на
маппинг обрыва сети, на captive-portal (HTML вместо JSON — это отсутствие связи, а не успех) и на
то, что 500 от сервера **не** считается потерей связи. Плюс стор связности целиком. 28 → 42 теста.

**Счётчики остаются отложенными** — решение владельца 2026-08-22, размен по статистике принят
осознанно.

**Гейт «на iOS нет ни одного пути к оплате» уронил новый тест** (`preflight.sh`, Apple 3.1.1):
тест на свой потолок ожидания брал платёжный путь как пример, а гейт грубый сознательно и ищет
подстроку по всему `src/`. Подстроен тест, не гейт: цена ошибки там — снятие приложения из стора.
Второй заход уронил уже сам КОММЕНТАРИЙ про этот гейт, содержавший ту же подстроку, — если будешь
писать про кассу вне `lib/payments/`, не цитируй путь дословно.

**Гейты:** `ux-researcher` + `impeccable` (HARD RULE #1/#3) — по плашке и по карте; расхождение в
приоритетах разобрано выше. Правки бэкенда нет; всё мобильное едет по OTA (новых нативных
зависимостей ноль, `onMapPress`/`onMapLoaded`/`reason` уже в codegen-спеке текущего бинаря).
**Перед публикацией OTA — `./scripts/preflight.sh --ota` владельцем (HARD RULE #4).**

### Раздел «Люди» в CRM: карточка, вещи, бан (2026-08-23)

Владелец: «добавь в админку раздел юзеров с их данными и выложенными шмотками + возможность
забанить юзера оттуда». **Гейты HARD RULE #1 пропущены по прямому указанию владельца** («нинадо
гейтов») — записано здесь, чтобы через полгода не искали, куда они делись. Дизайн-гейт не
применялся по ранее данному разрешению «на админку можно без дизайна».

**Бан не изобретался заново.** Механика та же, что у вердикта по жалобе (D-22/D-63):
`User.banned_until = now + N дней`, отдельного флага нет, проверка в `deps.get_active_user` и
`ws.py`, вещи забаненного уходят из выдачи (`services/feed_ranking.py`). Новое — только точка
входа: до этого забанить можно было ИСКЛЮЧИТЕЛЬНО через жалобу, то есть на человека, на которого
никто не пожаловался, управы не было вовсе.

**Граница бана, которую легко принять за поломку.** Забаненный НЕ может просить и принимать вещи,
выкладывать новые, гонять примерку и распознавание, пополнять баланс, класть вещи в гардероб. Но
он МОЖЕТ войти в приложение, листать ленту, писать в чатах уже существующих сделок и править
профиль — это граница D-22, бан отнимает действия, а не вход. Формулировка вынесена в
подтверждение в интерфейсе дословно: иначе «я же его забанил, а он всё ещё в приложении» читается
как баг. Понадобится «выкинуть насовсем» — это другая ручка (бамп `token_version` + проверка в
`get_current_user`), и заводить её надо осознанно.

**Что решено по ходу, без гейтов:**

- **Точных координат в карточке НЕТ.** `lat`/`lon` — самое чувствительное поле профиля, а для
  разбирательства «кто это и что он делает» хватает города и района. Поля, которого нет в ответе,
  невозможно случайно показать; на это есть тест.
- **Телефон отдаётся целиком** — это единственный идентификатор аккаунта в продукте, и человек из
  поддержки называет именно его. Взамен номер никуда дальше не уходит: в журнале модератора только
  `target_id`, тест это проверяет.
- **Снятие бана пишется в журнал наравне с баном** (новое значение `AdminAuditAction.USER_UNBANNED`
  + миграция `c3e5a7192d48`). Это отступление от правила «в журнал только необратимое», и оно
  осознанное: снятие бана — единственное здесь действие, которое УБИРАЕТ защиту площадки, а вопрос
  «кто вернул этого человека» встаёт ровно тогда же, когда и «кто забанил». Та же логика, что у
  ключей доступа, где пишется выключение, а не включение.
- **Модератора и удалённый аккаунт банить нельзя** (409). Бан не выкинул бы модератора из CRM
  (туда вход по паролю и ключу), зато отнял бы у него приложение — это всегда промах пальцем.
- **Срок бана ограничен 1…365 днями.** Всё, что дольше, по смыслу уже удаление аккаунта, и делать
  это опечаткой в поле ввода нельзя. Пустое поле = штатные `fraud_ban_days`, и интерфейс показывает
  это число, чтобы бан не оказывался длиннее, чем человек думал.
- **Вещи в карточке — ВСЕХ статусов**, включая отклонённые и снятые. В карточку заходят, когда с
  человеком что-то не так, и «десять вещей подряд отклонены модерацией» — как раз тот ответ, за
  которым пришли.
- **Посевные аккаунты в списке спрятаны** за отдельным тумблером: их десятки, они наши, и в списке
  живых людей они только шум.
- **Поиск по id — точный, по телефону и имени — подстрокой.** Первая версия искала id подстрокой,
  и тест это поймал: запрос «2» возвращал пользователя №2 вместе со всеми, у кого двойка есть в
  номере. По id ищут, когда знают его целиком (из жалобы), и мусор в ответе делал этот путь
  бесполезным.

**Попутно найдено:** CLAUDE.md обещает `DealStatus.HANDED_OVER`, в коде — `COMPLETED` (у `ItemStatus`
`HANDED_OVER` есть, отсюда и путаница). Поймал mypy на первой же сборке запроса.

**Проверки:** ruff, mypy (157 файлов), 15 новых тестов на раздел. Тесты закрывают не «ручка
отвечает 200», а границы: кого банить нельзя, на сколько нельзя, что оба направления попадают в
журнал, что координаты не утекают, что раздел закрыт от не-модератора и что бан РЕАЛЬНО
останавливает человека (после него защищённая ручка отвечает 403 `account_banned`).

**Telegram-бот в разделе** (дополнение того же дня). Владелец: «добавь у кого подключён тг-бот,
чтобы я понимал число подключений». Здесь легко соврать в плюс, поэтому:

- **Одной цифрой «сколько привязок» не отвечаем.** Заблокированная привязка из базы не исчезает
  (`TelegramLink` остаётся строкой-аудитом), и суммарный счётчик рос бы вечно, показывая охват,
  которого нет. В полосе над списком три числа врозь: подключено / заблокировали / отвязались,
  плюс доля от живых людей.
- **`ACTIVE` без `chat_id` — не подключение.** Это огрызок после релинка чата к другому аккаунту
  («последний привязавшийся забирает чат», D-65): состояние ещё ACTIVE, а писать уже некуда.
  Считается как «отвязался», на это есть тест.
- **Посевные и удалённые исключены из знаменателя** — иначе доля тихо занижается на наших же
  ботов и на тех, кого уже нет.
- **Канал ≠ уведомления.** `User.telegram_consent` — это согласие на уведомления, и оно живёт
  отдельно: галка может стоять у того, кто бота не подключал, и остаётся стоять у того, кто его
  заблокировал. В карточке подпись бейджа поэтому «Уведомления», а состояние канала — отдельный
  бейдж. Раньше он назывался «Telegram» и читался как «бот подключён».
- Фильтр «С ботом» показывает только реально достижимых; статистика над списком считается по всей
  базе и от фильтров НЕ зависит — иначе цифра менялась бы от того, что набрано в поиске.

**Проверки:** 22 теста на раздел, ruff, mypy. Три «падения» при первом прогоне оказались моими же
осиротевшими pytest-процессами: они делили тестовую базу и роняли друг другу схему (изоляция здесь
через `drop_all`/`create_all` на каждый тест). После `pkill` — все зелёные. Стоит запомнить: два
одновременных прогона в этом проекте дают правдоподобно выглядящие ложные падения.

**Выкатка:** нужна миграция `c3e5a7192d48` (новое значение enum'а) — то есть деплой бэка, иначе
кнопка «Снять бан» упадёт ровно так же, как падала кнопка выключения ключа. Админка — пересборка
образа.

### Разлогины на холодном старте: гонка рефреша (2026-08-24)

Владелец: «начало слишком часто выкидывать из апки на логин». Вводная от него же — «инет в РФ
медленный и тупой, юзеры переключаются с VPN на без VPN постоянно» — оказалась не фоном, а частью
механизма.

**Замер по логам прода** (2026-08-22 12:00 → 2026-08-24 12:41, 245 тыс. строк): `POST /auth/refresh`
вернул 401 22 раза, из них **13 — `token_reuse`**, при 100 успешных рефрешах. То есть **каждый
девятый рефреш заканчивался разлогином**. Задело 11 адресов из 90, ходивших в API.

Решающая цифра — не количество, а **разрыв**: медиана между успешным рефрешем и «кражей» —
**0.512 с**, минимум 0.031 с, 12 из 13 случаев в пределах десяти секунд. Кража так не выглядит: она
приходит с чужого адреса часы спустя. Это гонка нашего же клиента. Живой пример с одного IP:

```
18:34:44.679  POST /auth/refresh  200 OK
18:34:44.715  POST /auth/refresh  401 token_reuse   (через 36 мс)
18:34:44.734  GET  /users/me      401
```

**Механизм.** Оживление сессии при холодном старте ходило за токеном СВОИМ вызовом `refreshTokens`,
мимо одиночного полёта. Сплэш при этом отпускает человека в приложение через `SPLASH_MAX_WAIT_MS`
(1.5 с), не дождавшись ответа — на медленной сети экраны монтируются без access-токена, ловят 401 и
поднимают ВТОРОЙ рефреш с тем же refresh-токеном. Сервер читает повтор как кражу и вызывает
`bump_token_version` — **отзыв всей семьи токенов, включая пару, выданную 36 мс назад**. Живая
тридцатидневная сессия превращается в экран ввода телефона, причём ровно в тот момент, когда человек
открыл приложение что-то сделать.

**Починено в клиенте (эта правка, едет по OTA).** Одиночный полёт вынесен в `refreshOnce()`, и
оживление при старте идёт через него же. В `store/auth.ts` теперь ровно ОДИН вызов `refreshTokens`,
и это записано в докстринге как инвариант.

Регрессия закрыта тестом `store/__tests__/authRefresh.test.ts`: холодный старт + три параллельных
401 обязаны дать один запрос. Тест проверен на старом поведении — видит два вызова и падает.

**Серверная половина — отдельно, после security-гейта.** Клиентская правка не лечит второй путь:
человек переключил VPN посреди рефреша, запрос оборвался по 15-секундному таймауту, клиент повторил —
а сервер первый уже обработал. Честный повтор неотличим от кражи. Гейт (`security-reviewer`,
skill `senior-security`) вынес **revise** и переиграл предложенный вариант:

- **Кэшировать выданную пару в Valkey — отклонено как основной вариант.** Это кладёт 30-дневные
  refresh-токены в хранилище, где сейчас лежат только протухающие за минуты SMS-коды: дампа тома
  стало бы достаточно, чтобы забрать пачку живых сессий. Плюс TOCTOU между «пометил потраченным» и
  «записал пару» — конкурент падает ровно в тот отзыв семьи, который мы чиним.
- **Выдавать внутри окна новую пару — отклонено.** Это не откладывает детект, а **разветвляет
  семью**: клиент сохраняет только последнюю пару, вторая остаётся живой и осиротевшей на 30 дней.
  Каждая гонка утекала бы валидный токен, а вор внутри окна получал бы собственную ветку.
- **Принято: детерминированный преемник.** Токен не кешируется, а пересчитывается — HMAC от старого
  jti и момента траты, минт с фиксированными jti/iat/exp. Повтор внутри окна получает байт-в-байт
  тот же токен. Нового носителя секрета не появляется, гонки внутри окна нет по построению.
- **Окно 60 с, и сайзить его надо не по наблюдаемой медиане.** После клиентской правки под-секундные
  гонки исчезнут, и останется путь на 15 секунд — таймаут `postNoAuth`: сервер выдал пару, ответ
  потерялся при переключении VPN, клиент абортит и повторяет. 60 с = 4× этого таймаута и сильно
  меньше 30-минутного access. Выброс в 987 с окном не покрываем — это другой сценарий (процесс убит
  между ответом сервера и записью в хранилище), и окно под него дало бы четверть часа слепоты.
- **Окно закрывается досрочно**, если преемник уже потрачен: клиент ушёл дальше по цепочке — значит
  это не гонка. На практике сжимает «минуту слепоты» до сотен миллисекунд.
- **Проверки пользователя и `token_version` — ПЕРЕД решением «окно или кража»** и перед
  `bump_token_version`. Заодно чинит самостоятельную находку гейта: сейчас повторное предъявление
  уже мёртвого токена бампает версию снова, до 30 записей в `users` за 5 минут с одного адреса.
- **Логи.** Сегодня `token_reuse` пишется в INFO без `user_id`, и все 13 записей — шум. Развести:
  «повтор внутри окна» (INFO, ожидаемое, с возрастом траты) и `token_reuse` (WARNING с причиной)
  плюс пороговый ops-алерт. Иначе меняем один нечитаемый сигнал на другой.

**На проверку владельцу (в репозитории не видно, прод живёт в Coolify):** `maxmemory-policy` у Valkey
не должен быть `allkeys-*` — вытеснение ключей `rt:spent:*` молча выключает детект кражи; и должен
стоять `requirepass`. Детект уже сегодня fail-open при потере Valkey, правка это не ухудшает, но риск
надо видеть.

**Открыто, вне этой правки** (находки гейта): rate-limit рефреша по IP при общих VPN-выходах —
30 запросов на 5 минут делятся между всеми за одним узлом; отсутствие device-binding в
refresh-токене — это и есть настоящий апгрейд детектируемости кражи.

### Код в Telegram: лимиты запирали человека, а текст врал (2026-08-24)

Живая жалоба: у пользовательницы заблокированы входящие звонки (антиспам), SMS не доходит, «в
телеграмме как раз и не приходит», пробовала с VPN и без. «Вчера было норм через тг, а сегодня не
могу зайти».

**Канал оказался исправен.** Аналитика прода: 22 доставленных кода за месяц, вчера пять, сегодня
один. Несовпадение номера — **один раз за всю историю** (18 августа), то есть условие «номера должны
совпадать» узким местом не было.

**Заперли лимиты.** В логах за сегодня 37 отказов 429 на `/auth/telegram-ticket`, **все с одного
адреса** — с 10:47 до 12:30. Её. А когда лимиты отпустили:

```
12:53:03  тикет выдан
12:53:11  открыла бота
12:53:16  код доставлен     ← 13 секунд
```

Час сорок три против тринадцати секунд.

**Три дефекта, каждый чинится отдельно:**

1. **Текст врал.** Пауза 30 с и исчерпанный суточный кап отдавали ОДИН код `rate_limited` и один
   текст — «Слишком часто. Подожди немного». Для паузы это правда; для капа это ложь, ждать
   бесполезно до завтра. Она честно ждала и тапала полтора часа, потому что мы так сказали.
   Теперь `tg_cooldown` («Ещё N сек. — и можно запросить снова») и `tg_daily_cap` («на сегодня
   попытки закончились… напиши нам в поддержку»).
2. **Кнопка позволяла тапать раз в четыре секунды** (10:47:28, :32, :37, :53). Пауза тридцать. На
   экране кода теперь обратный отсчёт, кнопка на это время гаснет. Пока она молча тапается, её
   будут тапать.
3. **Лимит по адресу был жёстче суточного капа — и общий на выходной узел VPN.** `/auth/telegram-ticket`
   переиспользовал окно `/auth/request-code` (15/час). У request-code этот потолок защищает ДЕНЬГИ:
   каждый запрос — платная SMS или звонок. Тикет не стоит ничего и бесполезен без того, кто
   поделится с ботом совпадающим контактом. Заведён свой потолок `auth_tgticket_ip_*` = 60/час.
   Побочно: на общем выходе VPN, за которым сидят десятки человек, 15/час делились на всех.

Суточный кап на номер поднят с 5 до 20: он не защита от перебора (её держит 30-секундная пауза) и
не защита номера от спама — вход в ручку и так требует живой code-сессии, а её выдача капается
отдельно в `SmsService`.

**Тест поймал то, чего не было видно из кода:** первая версия правки поднимала суточный кап, а
падала на лимите по адресу — то есть кап был декоративным, реально резал IP. Отсюда и третий пункт.

**Проверки:** 11 тестов TG-фолбэка зелёные (три новых: разные ответы у паузы и капа; отказ по паузе
НЕ жжёт суточную квоту), ruff, mypy, мобильные 43 теста.

**Осталось не сделанным, вынесено владельцу:** у человека в её положении не было НИ ОДНОГО рабочего
выхода полтора часа. Честные тексты и поднятые лимиты сокращают вероятность, но запасного пути на
случай «все каналы закрыты» в продукте по-прежнему нет.

---

## B-66 ✅ 🐞 — перетаскивание вещей внутри шкафа не работает

**Наблюдение (владелец, 2026-08-24):** «драг вещей в апке внутри одного шкафа не работает — его
надо доделать».

**Где в коде:** `mobile/src/components/wardrobe/WardrobeAnimatedGrid.tsx`.

**Сначала — чего НЕ было сломано.** Перетаскивание реализовано сквозняком, и серверная половина
цела: `PUT /wardrobe/items-order` (`api/wardrobe.py:303`), запись `sort_order`
(`wardrobe_service.set_items_order`), сортировка при выдаче
(`order_by(sort_order.isnot(None), sort_order.asc(), id.desc())`), миграция `f8c3d1a27b04` и
зелёный тест `test_items_order_d95`, проверяющий круг PUT→GET целиком. Клиент подключён,
перестановка переживает рефетч. «Доделать» здесь означало не «дописать фичу», а починить геометрию.

**Причина — три сложенные, все клиентские:**

1. **Точка отсчёта замерялась один раз и больше никогда.** Попадание считалось от АБСОЛЮТНОЙ
   координаты пальца, которую переводили в координаты грида через `measureInWindow`, вызванный
   в `onLayout` хоста. Грид лежит внутри `ScrollView` под машхедом высотой ≈190px, а `onLayout`
   при прокрутке не срабатывает (`onScroll` на этом `ScrollView` нет вовсе — в комментарии рядом
   прямо написано «машхед уезжает со скроллом»). После первого же скролла точка отсчёта уезжала
   ровно на величину прокрутки, и попадание уходило на ряд-другой мимо. Скролл начинается примерно
   с седьмой вещи — то есть у любого непустого шкафа.
   Сверху накладывался вход сцены `FadeInRight` со стартовым `translateX: 25`: замер делался, пока
   сцена ещё ехала, и был смещён по горизонтали на пятую часть ячейки всё время жизни экрана.
2. **Промах молча означал «в конец шкафа».** `onReorderItem(dragId, idx ?? cellIndex.size - 1)`.
   Между рядами 38px пустоты, справа от последней вещи — тоже пусто. Человек целился в третью
   позицию, чуть не доводил палец — и вещь уезжала в самый низ.
3. **Во время перетаскивания не происходило ничего.** `onDragMove` в режиме перестановки первым же
   оператором делал `return` — ни подсветки цели, ни разъезда соседей. А на отпускании плитка
   анимированно возвращалась в точку, откуда её взяли. Если перестановка не применилась, человек
   видел ровно одно: поднял, потащил, отпустил, вещь вернулась. Это и читалось как «не работает».

**Что подсказало решение:** перетаскивание ЯЩИКОВ, которое у владельца работает, сделано
принципиально иначе — `DrawerEditGrid.tsx` считает целевой индекс арифметикой из собственного
смещения плитки, без `measureInWindow` и без реестра прямоугольников. Грид вещей был единственным
местом с хрупкой схемой «замер экрана + hit-test от пальца».

**Правка:**

- Цель считается от ЦЕНТРА перетаскиваемой плитки плюс смещение жеста — и то и другое в координатах
  грида. В сигнатуре `dragPointIn()` нет ни одной экранной координаты, поэтому прокрутке,
  анимациям входа и позиции экрана негде повлиять. `measureInWindow` удалён.
- Для перестановки — БЛИЖАЙШАЯ ячейка (`nearestCellIndex`), а не строгое попадание: любая точка
  грида есть какая-то позиция, промаха по смыслу не бывает. Для дропа на ящик строгое попадание
  СОХРАНЕНО: там бросок в пустоту обязан ничего не менять, иначе вещь сменит категорию от неточного
  движения.
- Подсветка цели включена в обоих режимах, с хаптикой на смене цели.

**Тесты:** `mobile/src/components/wardrobe/__tests__/wardrobeGridDrag.test.ts` — геометрия вынесена
в `gridGeometry.ts` (jest в проекте намеренно минимальный и компоненты не рендерит). Заперты два
свойства, а не числа: в расчёт цели не входит ни одна экранная координата, и на непустой сетке
цель есть всегда.

**Класс:** 🐞 баг. **Гейты:** не требуются (поведенческая починка без смены контракта).
**Едет OTA** — правка чисто клиентская, нативного кода не касается.

⚠️ **Смежное, НЕ чинил:** `setWardrobeItemsOrder` шлёт только вещи ТЕКУЩЕГО вида, а сервер
проставляет им `sort_order = 0..n−1`. Разные виды поэтому получают пересекающиеся номера. Сегодня
это невидимо (каждый вид фильтрует свой набор, общего списка вещей нет), но перестанет быть
невидимым в тот день, когда появится сквозной вид «все вещи».

---

## B-67 ⬜ ✨ ЭПИК — тренд-осознанность подбора (делать ВМЕСТЕ с улучшением алгоритма ленты)

**Решение владельца 2026-08-25:** «давай моду отложим, запиши её как то, что нужно делать
параллельно с улучшенным алгоритмом ленты». Ресёрч владельца лежит целиком —
[docs/research/trends-sources-2026-08-25.md](research/trends-sources-2026-08-25.md).

**Почему это ОДНА работа с лентой, а не две соседние.** Ранжирование ленты уже упирается ровно в
тот предел, который D-118 вчера пробил в гардеробе. Слой 4 Sprint 11 — «per-viewer аффинность **по
группам**»: лента персонализируется по `TOPS`/`BOTTOMS` и отличить свитер от майки не может, как
не могла погодная шкала до появления `warmth`. Тренду нужны атрибуты вещи; улучшенной ленте нужны
те же атрибуты; собираются они ОДНИМ вызовом `POST /vision/detect`. Сделать порознь — заплатить
дважды и получить два несогласованных набора признаков на одной и той же вещи.

Ресёрч приходит к тому же с другой стороны: «актуальные вкусы и микротренды — **из свайпов и
лайков**» (§1), «свайпы и гардероб непрерывно уточняют профиль» (§1), а гейт автоматизации звучит
как «образы с трендовой меткой получают заметно больше **правых свайпов**» (§Recommendations).
Сигнал у обеих задач один — свайпы.

**Что даёт ресёрч (кратко, детали в доке):**

- **6 вопросов онбординга** (тип фигуры · рост+размер · возраст-ДИАПАЗОН · стиль-архетипы ·
  случаи носки · стоп-лист) и — важнее — явный список того, чего **НЕ спрашивать**: вес, точный
  возраст, замеры в см, бюджет, «идеал фигуры», 12-сезонный цветотип вручную.
- **Что выводить автоматически, а не спрашивать:** цветотип и палитру, предпочитаемые фасоны,
  реальный размер, вкусы — из фото гардероба и свайпов.
- **4 источника трендов, ранжированные:** Wordstat API (объективная динамика спроса) · The
  Blueprint + BURO. (редакционная интерпретация) · Lamoda/Wildberries (что реально покупают) ·
  Pinterest Predicts (ранний сигнал). Чего избегать: Vogue Runway/WGSN (paywall, подиум),
  Woman.ru-tier (SEO-мусор), Telegram-каналы стилистов (нет API).
- **Пайплайн на Яндексе:** месячный cron Wordstat → Search API v2 отложенный (30,5 ₽/1000) →
  YandexGPT Lite (0,20 ₽/1000) → JSON-таблица `trends` в PostgreSQL. **Единицы-десятки рублей в
  месяц** — не бюджетный риск.

**⚠️ Два гейта, которые ставит сам ресёрч, и мы их НЕ проходим:**

1. **Этап 2 — тренды заносятся РУКАМИ** (10–15 строк), чтобы проверить гипотезу «тренды улучшают
   подбор» ДО вложений в cron. Переход к этапу 3 (автоматизация) разрешён только если образы с
   трендовой меткой собирают заметно больше правых свайпов.
2. **Порог входа в этап 2** — ≥100 юзеров с заполненным профилем и ≥20 свайпов.

**⚠️ И отдельный caveat ресёрча бьёт прямо в наш замер.** «Тренд без вещей под него бесполезен —
фильтруйте тренды по покрытию инвентарём». Замер первой недели гардероба (D-108): медиана 2 вещи,
наполнено 6 шкафов из 74, пользовательских полок ноль. Тренд-слой поверх шкафа из двух вещей даёт
не «мало», а ноль — матчить не с чем. **Мода — следствие наполненного гардероба, а не замена ему**,
и порядок работ обязан это уважать: сначала наполненность (повторный замер 2026-09-02…09-16),
потом атрибуты, потом тренды.

**Порядок работ, когда разморозим (по отдаче на вложенный час):**

1. **Цвет + силуэт в `vision/detect`** — тот же вызов, та же правка промпта и схемы, что у `warmth`
   (D-118): ни нового вызова, ни новых денег, ни новой трансграничной передачи. Кормит И тренды, И
   слой 4 ленты. Самое дешёвое и единственное, что компаундится.
2. **Ручная таблица `trends` + матчер** — этап 2 ресёрча, проверка гипотезы.
3. **Анкета из 6 вопросов** — дороже и рискованнее всего: правка воронки онбординга в альфе, где
   она и так тонкая. Ресёрч сам закладывает откат до 4 вопросов при завершаемости < 70 %.
4. **Пайплайн на Яндексе** — только после того, как гипотеза подтвердится. Единственная часть,
   которую можно построить и не узнать, что она была не нужна.

**Хранить негде — половине ответов нужна схема.** В `users` нет ни возраста, ни роста, ни размера,
ни типа фигуры, ни стиля. Размер, впрочем, у нас уже есть и ровно в предложенной ресёрчем шкале —
`ItemSize` (RU 40…56), но на вещах ЛЕНТЫ, не гардероба.

**Гейты перед кодом (HARD RULE #1):** `product-manager` + `business-analyst` (новая фича, ядро
подбора) · **`legal-advisor` обязателен** — тип фигуры, рост и размер это ПД и НОВАЯ цель
обработки, то есть правка согласия, а не просто колонки · `license-engineer` (Yandex Cloud
Search API / Wordstat / YandexGPT как новые SaaS-провайдеры) · `ux-researcher` (6 экранов
онбординга на женской аудитории).

**Юридическое из ресёрча, что легко проглядеть:** дословный текст статей The Blueprint / BURO. /
Lamoda републиковать нельзя — это чужой охраняемый контент. Суммаризатор обязан выдавать только
свои короткие дескрипторы тренда (название + вещи/цвета/силуэты), и запрет на цитирование пишется
прямо в промпт.

**Открытое, что ресёрч не закрыл:** ставка Wordstat API противоречива (официальная страница
тарификации — 0,02 ₽/запрос, Habr 2026 — «бесплатен в составе AI Studio»); free-tier Search API
официально не подтверждён. Сверять в консоли Yandex Cloud перед прод-запуском.

---

## B-68 ✅ 📝 — кадры примерки остаются после ухода со своего фото (НЕ баг, запись правила)

**Заведено как баг 2026-08-26, закрыто в тот же день как неверная посылка.** Владелец возразил:
«человек примерил на своей фотке, потом выбрал фигуру — как будто не надо подменять и
перепримеривать, пусть остаётся как есть». Возражение верное, ниже разбор.

**Что наблюдается.** Переключился с личного фото на готовую фигуру: исходник `tryon-model/…`
удаляется (`_drop_own_photo`), а кадры, сделанные из него, остаются — и в хранилище, и на
карточках образов с подписью «Примерен». Рядом может оказаться свежая примерка на выбранной
фигуре, то есть две карточки с одной подписью и разными телами.

**Почему это НЕ баг.**

- Кадр — исторический результат, который человек получил, иногда заплатив. Стирать его из-за
  смены настройки значило бы уничтожать чужую работу; вот ЭТО был бы баг.
- «Примерен» означает «этот образ примеряли», а не «на твоей нынешней модели». Путаницы,
  которую я приписал этой метке, в ней нет.
- Способ убрать кадры есть и он очевидный: удалить образ. `look_service.delete_look` возвращает
  ключ, роут стирает файл из хранилища (`api/wardrobe.py`, best-effort после коммита). На этом
  разваливается главный довод исходной записи — «деться от них некуда».

**Что осталось настоящего, и оно мельче.** На смену модели система реагирует двумя разными
способами: исходное фото удаляет, производные оставляет. Каждое по отдельности защитимо —
исходник больше не нужен (минимизация), результаты нужны, — но вместе это значит, что
«переключиться на фигуру» несёт два разных смысла в одном действии.

Чинится не удалением, а словами: **человек должен знать, что результаты примерок переживают уход
с личного фото и убираются вместе с образом.** Сейчас об этом не сказано нигде — ни в инструкции
«Как сфотографироваться», ни в согласии, ни в D-117, где производные кадры не рассматривались
вовсе. Это и есть открытый хвост записи.

**Смежное, того же класса:** замена своего фото на другое своё (`POST /wardrobe/model/photo`
поверх существующего) старые кадры тоже сохраняет. По той же логике это правильно.

**Кода не тронуто.** Развилка «чистить ли образы дня, платя за переотрисовку до девяти вызовов
fashn» снята — она была следствием неверной посылки.

---

## B-69 ✅ 🐞+✨ — лукбук на манекене, примерка внутри образа, ручная раскладка (2026-08-26)

**Вводная владельца.** «Прогони гейт и impeccable по экрану списка образов. Как будто стоит их
показывать как раньше — просто шмотками, но на манекене (силуэт женщины), а не на фотке. А если
примерка была — показывать её внутри образа. Плюс мне надо, чтобы шмотки внутри конструктора можно
было таскать по контейнеру, увеличивать, уменьшать и вращать пальцами.» Отдельным пунктом висел
незакрытый дефект с прошлого захода: «карточки разные» (скриншот ряда с плитками разной высоты).

**Что было не так.**

1. **Высота плиток.** Карточка примеренного образа показывала сам кадр (пропорция 768×1376), не
   примеренного — коллаж, чья высота бралась из содержимого. Это два разных способа мерить высоту,
   а не одна плохо настроенная величина: свести их можно было только убрав один. Скелетон загрузки
   (`height={168}`) не совпадал ни с тем, ни с другим — «правильного» числа для него не
   существовало.
2. **Оплаченная примерка.** Кадр на обложке был единственным местом, где человек видел результат.
   Внутри образа его не показывали вовсе: `serverTryOn` уходил в шторку и открывался ТОЛЬКО тапом
   по пилюле «Примерить». То есть человек, уже заплативший, чтобы увидеть своё, должен был нажать
   кнопку «сделать это ещё раз» — те же условия, что дали инцидент 2026-08-01.
3. **Раскладка.** Вещи стояли строго по детерминированной позе, подвинуть их было нельзя.

**Как починено.** Подробности и обоснования — [D-119](DECISIONS.md#d-119). Коротко: один сорт
карточки (вещи на контурном croquis-манекене), плитка получает `width` снаружи и считает масштаб от
неё, кадр примерки живёт под `Segmented` «Раскладка · Примерка» над сценой композера и открыт по
умолчанию, режим ручной раскладки пишет дельту (сдвиг, масштаб, поворот) в четыре новых поля
`look_items` через один `PUT` по «Готово».

**Файлы.** `mobile/src/components/wardrobe/LookStage.tsx` (манекен, слой `Movable`, ширина),
`mobile/src/screens/wardrobe/LooksScreen.tsx` (один сорт карточки, `TILE_W`/`TILE_H`),
`mobile/src/screens/wardrobe/LookComposerScreen.tsx` (переключатель, режим раскладки, панель),
`mobile/src/assets/mannequin.png`, `backend/app/models/look_item.py`,
`backend/alembic/versions/d7f1c4a90b26_look_item_layout_d119.py`, `backend/app/schemas/wardrobe.py`,
`backend/app/services/look_service.py`, `backend/app/api/wardrobe.py`.

**Отдельно стоит запомнить — про манекен.** Первым заходом я нарисовал силуэт кодом: генератор на
безье, две итерации подбора пропорций. Ровно та же ошибка, что уже описана в `lib/stackArts.ts` про
картинки стопок («процедурную стопку пробовали дважды, третьей попытки не будет»). Владелец
посмотрел и принёс готовый croquis-шаблон, генератор и заглушка удалены. Правило подтверждено:
**рисунок берётся готовым.** Заодно контур оказался лучше заливки и по существу — он читается как
лекало, а не как чьё-то тело, что и требовал гейт UX.

**Проверка.** Бэкенд: 19 тестов раздела (6 новых — дефолт `layout: null`, круговой рейс, сброс
пустым списком, границы 422, игнор вещи не из образа, изоляция по владельцу), ruff, mypy (163
файла). Мобилка: tsc, eslint, 57 тестов.

**Тип:** 🐞 баг + ✨ фича (смена контракта). **Гейты:** `product-manager` + `ux-researcher` (оба
REVISE → правки учтены), HARD RULE #3 `impeccable`. **Лицензия:** манекен с pngtree, принёс
владелец — уведомление `license-engineer`, как с D-101.

⚠️ **Требует деплоя бэка с миграцией** `d7f1c4a90b26` (четыре nullable-колонки). Старый клиент с
новым бэком работает без изменений: поле `layout` он просто не читает. Новый клиент со старым бэком
получит `layout: undefined` и нарисует автопозу, но `PUT /looks/{id}/layout` вернёт 404 — то есть
раскладка не сохранится, о чём человек узнает из тоста. Порядок: бэк, потом OTA.

⚠️ **Принятый риск приоритета:** оба гейта сказали, что узкое место — наполнение шкафа, а не
настройка образа. Владелец заказал жесты зная это (см. D-119).

---

## B-70 ✅ 🐞 — вещи образа не таскались: три механизма попадания пальца (2026-08-26)

**Как выглядело.** «Не могу перетаскивать пальто, вместо перетаскивания скроллится весь экран.
Футболка перетаскивается нормально.» Позже: «клик по футболке в пределах контейнера не реагирует,
за пределами реагирует».

**Почему стоит прочитать целиком.** Я выдвинул три версии подряд и все три были неверны: перекрытие
квадратных боксов, вылет за границы контейнера, порядок слоёв. Причина нашлась только когда владелец
предложил нарисовать рамки, а я к ним добавил третью — границы НЕПРЕОБРАЗОВАННОЙ обёртки. Вывод для
следующего раза: спор о попадании пальца решается рисованием прямоугольников, а не рассуждением.
Три версии стоили примерно часа.

**Что оказалось на самом деле — три независимых механизма, все про границы родителя:**

1. **Обёртка не едет вместе с вещью.** У каждой вещи был внешний `Animated.View` на её месте ПО
   РАСКЛАДКЕ (анимация появления) и внутренний — с ручным сдвигом. iOS не спускается в ребёнка,
   если точка вне границ родителя (`UIView.hitTest` возвращает nil до перебора детей). Сдвинутая
   картинка уезжала за собственную обёртку, и живой оставалась только их общая часть. Отсюда
   «реагирует по краям» и полная непредсказуемость.
2. **Пустая обёртка соседа перехватывает касание.** Обычная `View` — полноценная мишень, включая
   прозрачные углы. Обёртка вещи, лежащей выше, съедала палец над вещью, лежащей ниже, и до той
   очередь не доходила.
3. **Вложенная поза с поворотом** повторяла (1) на уровень глубже: `pose` с `translateX`/`rotate`
   жила отдельной `View` внутри, и её содержимое тоже выходило за границы родителя.

**Как починено.** Общего контейнера колонны больше нет. Каждая вещь — **свой слой во весь кадр** с
`pointerEvents="box-none"`: вещь всегда внутри своего родителя, куда бы её ни утащили, а пустая
площадь слоя перестала быть мишенью — ею осталась только картинка. Позиции считаются от центра
кадра теми же числами, что раньше давал flex (`colH` = сумма ростов с перекрытиями), поэтому
композиция не изменилась. Наклон из позы сложен с ручным поворотом в ОДНУ трансформацию.

**Попутно, тем же разбором, закрыты ещё две вещи:**

- **«Отображение не совпадает» между лукбуком и конструктором.** Сдвиг хранился в долях КАДРА, а
  размер вещей считается от базы сцены (`COMPACT_BASE`). В плитке кадр узкий, а сцена в нём
  относительно крупнее, поэтому одна и та же раскладка давала две разные картинки. Единицы сдвига
  переведены в базу сцены — теперь он масштабируется ровно как сами вещи.
- **«Не могу перетащить пальто правее».** Предел сдвига был общей константой, а исходные точки у
  вещей разные: пальто по композиции левее центра, и симметричная доля давала ему меньше хода
  вправо. Предел теперь считается ОТ КАДРА и свой у каждой вещи, с разрешением свесить за край
  половину вещи. Дальше нельзя намеренно: за краем кадр обрезает и картинку, и попадание разом.

**Чего эта починка НЕ делает.** Хит-бокс по-прежнему квадрат, а не силуэт вещи: две налезающие
вырезки разбираются по правилу «сверху лежащая забирает палец». Тап выносит вещь на передний план
(D-119), и это же остаётся способом добраться до нижней.

**Файлы.** `mobile/src/components/wardrobe/LookStage.tsx` целиком по слою позиционирования.

**Проверка.** tsc, eslint, 57 тестов мобилки; вживую владельцем на симуляторе — по трём цветным
рамкам (хит-бокс, обёртка, контейнер), снятым после подтверждения.

**Тип:** 🐞 баг. **Гейты:** не требуются (починка поведения без смены контракта; сам режим раскладки
проходил гейты в D-119).

---

## B-71 ✅ 🐞 — рендер образа дня уходил в никуда и показывал не ту фигуру (2026-08-26)

> ⚠️ **Вторая половина этой записи ОТМЕНЕНА вечером того же дня** — см. «B-71 отменён» ниже и
> D-123. Всё, что написано тут про сброс кадров при смене фигуры (`drop_today_renders`,
> `_reset_today_renders`, гард `same_figure`, сверка фигуры в воркере), — историческая запись:
> этого кода в репозитории больше нет. Первый дефект (приглашение прятало ленту) остался
> починенным.

Два дефекта, оба родились в одной правке и оба найдены гейтом D-120 в тот же день. Проверены по коду
руками перед починкой.

**Общая причина.** Владелец снял правило «фигура не выбрана — не рендерим» и потребовал рисовать
образ дня всем, у кого он собирается, на средней фигуре. Правка ушла в бэкенд одним куском, а
клиент и соседние ручки остались жить по прежнему правилу.

**Дефект 1: платили за кадр, которого никто не увидит.** `TodayStrip` первой же веткой проверял
«модель не выбрана» и вместо ленты показывал приглашение выбрать фигуру. То есть кадр заказывался и
оплачивался ровно для того человека, ради которого он и рисуется, — и не показывался ему никогда.
Комментарий в том месте гласил «рендерить не на ком»: верный до обеда и устаревший после правки.
Починено: лента показывается всегда, приглашение переехало под неё и сменило текст на «образ показан
на средней фигуре, выбери свою».

**Дефект 2: выбрал XL — видишь M.** Смена фигуры (`PUT /wardrobe/model`, `POST /wardrobe/model/photo`)
не сбрасывала уже нарисованный кадр, а отрисовка ставится только образам без кадра
(`tryon_result_key is None`). Кадр на средней доживал до конца суток — ровно на том экране, который и
вёл человека к выбору фигуры. Починено: смена фигуры сбрасывает сегодняшние кадры
(`daily_look_service.drop_today_renders`), снимает redis-маркер «уже отрисовано» и удаляет старый
файл; следующее открытие рисует на выбранной.

**Урок.** Одностороннее снятие правила оставляет его копии живыми в соседях. Правило «не рендерим без
фигуры» жило в трёх местах: в резолвере модели, в ветке ленты и в условии постановки рендера. Снял в
одном — два других молча продолжили работать по-старому, причём одно за деньги.

**Проверка.** Два теста: отрисовка на средней фигуре без выбора и полный путь «выбрал XL → старый
кадр удалён, новый поставлен на XL». Плюс переписан тест, утверждавший снятое правило.

**Тип:** 🐞 баг. **Гейты:** находки гейта D-120, починка без смены контракта.

---

## B-72 — корзина в конструкторе стирала память подбора (2026-08-26)

**Симптом, которого никто не видел.** Открыть образ дня в конструкторе и нажать корзину — строка
удалялась насовсем (`DELETE /wardrobe/looks/{id}`). Кнопка не различала образ дня и собранный
руками, хотя состояние `isDaily` в экране уже было.

**Почему это не косметика.** Строки образов дня — рабочая память подбора: `_recently_shown` и
`_shown_combos` читают их за последние 14 дней, чтобы не повторять вещи и составы. Удалённая
строка выпадает из этой памяти, и отвергнутый состав через несколько дней предлагается заново — то
есть человек получает ровно то, от чего только что отказался, и убеждается, что подбор его не
слышит. Дыра была открыта с появления конструктора для образов дня и молчала: тесты про ротацию
удаления не трогали, а вручную сценарий «удалил и подожди три дня» никто не проходил.

**Починка.** У образа дня корзина ведёт на скрытие (`POST /wardrobe/looks/{id}/hide`, D-121):
строка живёт, память цела, из ленты предложение уходит. Текст подтверждения тоже другой — «Скрыть
образ? Он пропадёт из ленты. Завтра будет новый», без обещания необратимости, которой здесь нет.
Свой образ удаляется как удалялся.

**Урок.** Кнопка, одинаковая на вид, обязана различать сущности, у которых разная цена ошибки.
Здесь одна и та же таблица держит два разных вида объектов (`daily_on IS NULL` — контент, иначе —
память алгоритма), и любое разрушающее действие над ней обязано спросить, с каким видом имеет дело.

**Проверка.** Тест «скрытие не покупает новый образ» + тест «свой образ скрыть нельзя» (400
`not_daily`) в `tests/test_wardrobe_daily.py`.

**Тип:** 🐞 баг. **Гейты:** находка UX-гейта D-121, проверена по коду руками.



---

## B-71 отменён — «выбрал XL, вижу M» больше не считается багом (2026-08-26)

Утром 2026-08-26 гейт D-120 нашёл, а я починил: смена фигуры не сбрасывала сегодняшний кадр, и
человек, выбравший XL на экране, который к этому выбору и приглашает, до конца суток смотрел на
среднюю фигуру. Починка сбрасывала кадры и заказывала новую цепочку.

Вечером того же дня владелец развернул решение (D-123): слейт суточный, смена фигуры его не
трогает, новая фигура применяется со следующих суток. Возражение ему было названо — что именно это
чинили утром и почему, — и подтверждено.

**Что осталось от B-71.** Второй дефект того же дня — приглашение под лентой пряталось, пока
фигура не выбрана, из-за чего мы платили за кадр, которого человек никогда не увидит, — жив и
починен: лента показывается всегда, приглашение переехало под неё.

**Урок не про код.** Правильность здесь зависела не от логики, а от того, чего хочет владелец: оба
поведения внутренне непротиворечивы. Стоило спросить утром, а не выводить из «человек выбрал — надо
показать».

---

## B-73 ✅ 🐞 — Telegram звался напрямую с РФ-хоста: просьба оплатить не доезжала (2026-08-27)

**Симптом.** В логе прода, подряд: `tgbot sendMessage failed: ConnectTimeout` → `POST
/wardrobe/looks/15/tryon -> 402 look_no_credits` → `POST /billing/nudge -> 204`. Человек упёрся в
нулевой баланс примерок, бэкенд честно попросил бота написать ему про оплату — и сообщение не ушло.
Наружу ошибки нет: ручка нуджа отвечает 204 всегда, «привязан юзер или нет, наружу не сообщаем».

**Причина.** Все четыре исходящих вызова Bot API (`tg_bot_service._api`, `send_ops`,
`tg_code_service`, проба `getWebhookInfo` в `ops_service`) шли голым `httpx.AsyncClient` без
прокси. `api.telegram.org` с РФ-хоста отвечает через раз.

**Это было известно и залечено с другой стороны.** За неделю 02–09.08 `/health/deep` отдал 59
пятьсот-третьих, из них **28 таймаутов до api.telegram.org** и один `ConnectError` туда же. Тогда
починили монитор: пробу `tg_bot` сделали «мягкой», чтобы одиночный обрыв не будил ночью
(`_SOFT_CHECKS` в `ops_service`). Решение для монитора верное — четыре ложные тревоги в сутки
убивают доверие к нему, — но транспорт после этого чинить стало некому: сигнал пропал, а дыра
осталась. Вылезла она там, где дороже всего: на единственном пути, которым мы просим денег.

**Починка.** Bot API переехал на тот же KZ-туннель, которым ходят Anthropic и fashn
(`egress.telegram_client`, флаг `telegram_via_proxy`, по умолчанию включён). Проба здоровья ходит
ТЕМ ЖЕ клиентом — иначе монитор мерил бы маршрут, которым настоящий трафик не идёт.

**Что это НЕ чинит.** Если у прокси есть список разрешённых хостов, `api.telegram.org` надо внести
в него отдельно: тогда `ConnectTimeout` сменится на `ProxyError`. Проверяется пробой `tg_bot` в
`/health/deep` сразу после деплоя. Откат — `TELEGRAM_VIA_PROXY=0`.

**Рядом, в тот же день и зеркально:** погода ездила через этот же прокси, которым пользоваться не
должна была (`ProxyError`, температура пропала у всех). Один и тот же класс ошибки в обе стороны —
маршрут наружу выбирался не по свойствам сервиса, а по тому, задана ли переменная в окружении.

**Тип:** 🐞 баг. **Гейты:** найдено по логу владельца, причина подтверждена по коду.

## B-74 🐞 — «Своё фото» модели: галерея молчала, шторка прав всплывала после закрытия экрана (2026-08-27)

**Симптомы (owner).** На экране «как сфотографироваться»: (1) выбор из галереи — галерея
закрывается и ничего не происходит; (2) «Сделать фото» — приложение молчит, шторка «нужны права»
видна только потом, и в ней кнопка «Понятно» вместо пути к выдаче прав.

**Причина одна, архитектурная.** `ModelPhotoSheet` — полноэкранный НАТИВНЫЙ `Modal`, то есть
отдельное окно поверх приложения. А вся обратная связь (`AppToast`, `AppDialog`) смонтирована в
корневом окне App.tsx — и рисуется ПОД модалкой. Каждый тост с этого экрана («не получилось
сохранить», «фото тяжёлое») улетал в никуда; `notifyDialog` о правах камеры презентовался в
невидимом корневом окне и показывался, только когда человек закрывал экран. Сверху два
усугубления: путь «кадр выбран, но не прочитался» молчал и по коду (без единого тоста), а на
время загрузки не было никакого индикатора — busy лишь слегка гасил кнопки.

**Фикс** ([ModelPhotoSheet.tsx](../mobile/src/components/wardrobe/ModelPhotoSheet.tsx)):
- внутрь `Modal` смонтированы СВОИ хосты: `GestureHandlerRootView` (на Android жесты RNGH в
  чужом окне глухи) + `BottomSheetModalProvider` + второй `AppToast` (чистый подписчик стора,
  видимый экземпляр всегда один) — «оконное правило» записано в докстринг компонента;
- права камеры — две локальные `ConfirmSheet`-шторки по проверенному флоу `AddWardrobeSheet`:
  blocked → «Открыть настройки» (`Linking.openSettings`) / «Из галереи»; once → «Выбрать из
  галереи» / «Не сейчас». `ConfirmSheet` получил опциональный `onCancel` (только по явному тапу,
  не по свайпу/бэкдропу);
- немой путь галереи озвучен («Не получилось открыть фото. Выбери другое.»), у загрузки появился
  спиннер и «Сохраняем…» ([ModelPhotoGuide.tsx](../mobile/src/components/wardrobe/ModelPhotoGuide.tsx));
- тот же класс дыры закрыт в [DailyLookHost.tsx](../mobile/src/components/wardrobe/DailyLookHost.tsx):
  тост ОШИБКИ сохранения образа жил под открытой модалкой (успех закрывал её и потому «работал»).
  Остальные нативные модалки гардероба тостов/диалогов изнутри не шлют — проверено грепом.

**Урок.** Глобальный `notifyDialog`/тост из-под нативного `Modal` звать нельзя — он физически в
другом окне. Проверки: tsc, eslint, jest 151/151 зелёные.

**Тип:** 🐞 баг. **Гейты:** не требуются (багфикс без поведенческих изменений контракта).

## B-75 🐞 — «Своё фото» модели умирало на клиенте: FormData через api() (2026-08-27)

**Симптом.** Выбор фото для своей модели: тост «Нет связи. Попробуй ещё раз.» — при живой сети и
работающей примерке. В логе бэка запроса НЕТ вообще: он не доезжал.

**Причина.** `setTryOnModelPhoto` — единственное из девяти multipart-мест приложения, ушедшее
через `api()` вместо `apiForm()` ([wardrobe.ts](../mobile/src/api/wardrobe.ts)). `api()` жёстко
ставит `Content-Type: application/json`, а RN-fetch для FormData обязан выставить
multipart-boundary сам — запрос умирал на клиенте, catch-all превращал это в «Нет связи»
(status=0). Плюс у `api()` потолок 15s против аплоадных 120s у `apiForm`.

**Почему так долго жил.** Сломан с рождения фичи (`4108aac`, ушёл в прод-OTA) — то есть **на
проде «Своё фото» не работало ни у кого ни разу**. Не всплывало, потому что вторая ошибка (B-74)
глушила все тосты этого экрана: «выбрала фото — ничего не произошло». Диагноз стал возможен
ровно после того, как B-74 дал ошибкам голос — и первым же голосом оказалась настоящая причина.

**Фикс.** Одна строка: `apiForm<TryOnModel>('/wardrobe/model/photo', form)` + комментарий-часовой
у вызова. Проверка: tsc, eslint зелёные; дев-флоу целиком (галерея → загрузка → предпросмотр).

**Тип:** 🐞 баг. **Гейты:** не требуются (багфикс). **Прод:** чинится следующим OTA вместе с B-74.

## B-76 🐞 — «Переснять» и закрытие всё равно применяли своё фото (2026-08-27)

**Симптом (owner).** Выбрал фото → «Переснять» → закрыл модалку — кадр всё равно стал моделью и
показывается в образах.

**Причина.** Кадр уезжал на бэк ПРЯМО при выборе, «предпросмотр» показывал уже применённое, и
отменить было нечем: бэк удаляет прежний кадр при заливке нового (восстановить нельзя
физически). «Подходит» был декорацией.

**Фикс** ([ModelPhotoSheet.tsx](../mobile/src/components/wardrobe/ModelPhotoSheet.tsx)):
предпросмотр стал ЛОКАЛЬНЫМ кандидатом, сохранение — только по «Подходит» (с loading-состоянием);
«Переснять»/закрытие выбрасывают кандидата без следа. Попутно по владельческим правкам: вторая
кнопка превью ведёт туда, откуда кадр пришёл («Переснять» ↔ «Выбрать другое» по источнику),
клетка «Своё фото» — первой в барабане выбора фигуры, у превью-кадра появился радиус.

**Тип:** 🐞 баг. **Гейты:** не требуются. **Прод:** едет тем же OTA, что B-74/B-75.

## B-77 🐞 — «В этом норм»: юбка при +8, шорты при +10 (2026-08-28)

**Симптом (owner, прод-скрины).** Образ дня: юбка с голыми ногами при +8° и джинсовые шорты при
+10° — оба раза бейдж «в этом норм». «Я бы замёрз насмерть».

**Корень — многослойный** (ресёрч-прогон 3 линий + ручное воспроизведение, все числа проверены
прямым вызовом кода):
1. Кривая группы BOTTOMS плоская (74…80 на −15…+35) — отвечает «нужен ли низ вообще», и вещь
   без warmth падает ровно на неё: юбка при +8 = 80/100 = джинсы. «Норм» неотменяемо до −30°.
2. Отборочный порог 30 недостижим для низа/верха/обуви: минимум LIGHT-шорт на всём домене — 30.8.
   Голые ноги не отсеивались НИКОГДА.
3. Даже честный LIGHT пересекал порог комфорта 62 только на +7.3 — порог калиброван по кривым
   ВЕРХА и на плоском низе ложится иначе.
4. warmth=NULL — массовое штатное состояние (импорт из ленты его не ставит, детект без
   трансграничного согласия не зовётся, «юбка» в промпте отсутствовала, PATCH-а нет).
5. Оси «открытое тело» не существовало: атомарная категория (Шорты/Юбки) при импорте в шкаф
   молча выбрасывалась, у вещи оставалась только группа. Дождь/снег/ветер для низа = 0.0.

**Фикс:**
- **Ось открытости**: `WardrobeItem.category_key` — снимок атомика источника (миграция
  `e7f2a9c45d18` с бэкфиллом вещей из ленты по живому `item_id`); `weather_score` получил
  `_EXPOSURE_SHAPE` по атомикам BOTTOMS_SHORTS/BOTTOMS_SKIRTS/TOPS_TOPS: отсев до ~t_eff +8.3,
  «будет прохладно» до ~+15.9, лето — без штрафа; WARM-тег гасит штраф ×0.25 (шерстяная
  макси-юбка — тоже BOTTOMS_SKIRTS). OWN-вещи без атомика штрафа не получают — не угадываем.
- **Бейдж**: сумки и аксессуары исключены из вердикта (`_BADGE_GROUPS`) — их кривые не
  согласованы с порогом 62: любой образ с сумкой говорил «будет прохладно» даже в +35.
- **Промпт детекта**: «юбка выше колена» и «шорты (любые, включая джинсовые)» → LIGHT; «юбка
  миди из плотной ткани» → MID.
- **Тесты полосы +5…+15** (не покрывалась ни одним кейсом — потому 928 зелёных молчали):
  5 новых, мутация «выключить ось» убивает 2.

**Осталось на этап 2** (записано, не потеряно): warmth при импорте из ленты; PATCH ручной
правки warmth; донести `off_weather` до клиента; `comfort_band()` — мёртвый код заказанной
подписи; атомик для OWN-вещей из детекта.

**Тип:** 🐞 баг. **Прод:** бэкенд-деплой (миграция внутри старта) — OTA не нужна.

**Этап 2 (2026-08-28).** Всё из «Осталось на этап 2» закрыто:

- **Дефолтное утепление по атомику**: `weather_score.default_warmth()` — единственный источник
  правды (юбки/шорты/топы/сарафаны LIGHT — MID ослабил бы exposure ×0.6 и воскресил B-77; очки
  LIGHT — иначе возвращается баг D-118; куртки MID — открытый остаточный риск). Применяется в
  местах записи: `add_feed_item` (у ленты vision недостижим — дефолт единственный сигнал) и
  `add_own_item` (фолбэк после vision, FR-1.3). Бэкфилл старых строк — миграция `f4d8b2a91c37`.
- **`off_weather` доехал до клиента**: колонка `looks.off_weather` (та же миграция), пишется
  слейтом, копируется `copy_look`, отдаётся в базовом `LookRead`; мобилка подписывает такой
  образ сама, независимо от баджа (бадж пересчитывается и может честно молчать «в этом норм»).
- **`comfort_band()` ожил и стал повещевым**: сигнатура по вещам (утепление + открытость),
  полоса у «верх+низ» больше не всегда весь домен; порог — `COMFORT_GATE` 62, не отсев 30
  (по отсеву «платье+куртка» снова давали забракованные владельцем «+4…+20»; замер в докстринге);
  отдаётся ТОЛЬКО у off_weather-образов (`DailyLookRead.comfort_band`, BA FR-4.1). Копия подписи
  утверждена UX-гейтом: «Собран без учёта погоды — хорош для +18°…+25°» (рамка процесса, не
  исхода — не спорит с баджем; без полосы остаётся первая половина).
- **Атомик для OWN из детекта**: `category_key` в vision-туле (enum каталога) + обязательный
  гейт консистентности группа↔атомик (FR-5.2) + прокидка до `add_own_item` с whitelist по живой
  таблице Category до заливки фото. Существующие OWN не перегоняются (D-126).

Пункт «PATCH ручной правки warmth» закрыт решением владельца: дефолты по атомику вместо ручной
правки — таблица покрывает массовый случай, а редактор тепла на вещь остался бы поверхностью,
которую пришлось бы объяснять. **Прод:** бэкенд-деплой (миграция внутри старта) + OTA (подпись
off_weather и полоса в мобилке).

## B-78 🐞 — два немых места: погода без города и метрика, которая всегда «91» (2026-08-29)

Оба найдены разбором суточных прод-логов, оба — про наблюдаемость: код работал, но врал наружу.
Ни одного 5xx за 19 часов и 2821 задача воркера без сбоя — тем важнее, что эти два места по логам
выглядели нормальными и в инциденте увели бы диагностику не туда.

**1. Погода: подбор без погоды уходил молча.** `weather.get()` возвращал `None` без единой строки
лога на двух ветках — «город пуст» и «город вне `CITY_CENTERS`». За разбираемые сутки такой случай
был один (открытие гардероба в 15:34, кэш города протух в 12:09, обращения к OpenWeather нет,
предупреждения тоже нет).

⚠️ **Уточнение по замечанию владельца (важно для будущих диагностик).** Города ВНЕ списка у
пользователя быть не может: ручной выбор валидируется против `SUPPORTED_CITIES`
(`api/users.py`, 422 на чужой город), а GPS-путь берёт ближайший город из `CITY_CENTERS` и, если
точка далеко от всех, `city` просто НЕ ТРОГАЕТ (`resolve_city → None`) — никакого «подставим
Москву» в коде нет. То есть живая ветка ровно одна: **`city` пустой**. Так и было в найденном
случае — это служебный аккаунт модерации (`city=null`, запрос с админского IP).

Почему ветку «вне списка» всё равно логируем: она станет достижимой в день, когда город УБЕРУТ из
`CITY_CENTERS`, а у людей он уже проставлен в профиле. Тогда эта строка — единственное, что
отличит «география сузилась» от «погода молчит непонятно почему».

Отдельным следом остаётся вопрос к данным: пользователи, прошедшие онбординг ДО фикса D-49, могли
получить `district` без `city` — у них подбор идёт без погоды прямо сейчас, и ворнинг это покажет
(проверка одним запросом: `select count(*) from users where district is not null and city is null`).

Фикс: ворнинг с именем города и подсказкой «расширить географию или закрыть онбордингом», плюс
отдельная строка на «в профиле вообще нет города». **Раз на город за жизнь процесса** —
клиент гардероба дёргает `/wardrobe/daily` по пять раз в минуту, и построчный лог был бы шумом, а
не сигналом; потеря памяти при рестарте безвредна. Внешних вызовов наблюдаемость не стоит.

**2. `counters_healed: 91` — метрика, равная размеру каталога.** Ночной `heal_feed_counters`
возвращал число нетерминальных вещей в scope, а крон печатал его под именем «healed». Читалось как
«починили 91 счётчик», хотя дрейфа могло не быть вовсе: по этой метрике невозможно было отличить
здоровый быстрый путь от сломанного.

Фикс: три UPDATE переписаны в форму «CTE со значением → пишем только разошедшиеся строки»
(`IS DISTINCT FROM`). `rowcount` стал честным числом починок, а ночной прогон перестал переписывать
все девяносто строк ради нуля изменений. Крон отдаёт два числа — `counters_fixed` и `items_checked`:
«сколько починили» без «сколько проверили» так же нечитаемо, как прежняя единственная цифра.

**Тесты.** Город вне списка логируется ровно один раз на повторных вызовах и не стоит вызова
провайдера; инъекция дрейфа в три счётчика одной вещи → `(fixed, scope) == (3, 1)`; повторный
прогон по чистому каталогу → `fixed == 0`.

**Прод:** правки бэкенда, едут ближайшим деплоем; OTA не требуют.

## B-79 🐞 — два рефреша подряд: пакет запросов уходил протухшим токеном (2026-08-29)

**Симптом (разбор прод-логов бэка за сутки).** На КАЖДОМ холодном старте и возврате приложения из
фона клиент выстреливает пакетом из 7–9 запросов экрана плюс WS-рукопожатие — все с уже мёртвым
access-токеном. За сутки: **45 ответов 401 восемью всплесками**, **6 отбитых WS-рукопожатий**
(`connection rejected`), **23 рефреша на ~20 открытий**. И в **трёх случаях из двадцати** рефреш
случался ДВАЖДЫ с разрывом меньше двух секунд:

```
06:46:42.349  POST /auth/refresh 200
06:46:42.621…753  семь запросов экрана → 401
06:46:42.928  POST /auth/refresh 200   ← второй, через 579 мс после первого
```

Те же пары в 09:19:08.262/.739 и 18:54:33.2/:34.8.

**Почему это баг, а не шум.** Сегодня оба рефреша вернули 200 — второй успел взять ротированный
токен. Но `jti` одноразовый: `auth_service.rotate_refresh` при предъявлении уже потраченного
refresh'а считает это кражей → `bump_token_version` → отзыв ВСЕЙ семьи токенов → принудительный
разлогин живой тридцатидневной сессии → повторный вход через **платную SMS**. Это ровно инцидент
B-08 («13 разлогинов на 100 рефрешей, каждый девятый»), стоящий в одном шаге от повторения.

**Корень — вторая половина той же гонки.** B-08 закрыл ОДНОВРЕМЕННЫЕ рефреши одиночным полётом
(`inflight ??= …`, сброс в `finally`). Но `inflight` живёт ровно столько, сколько летит сам
рефреш, а 401 у запросов асинхронный: запрос, ушедший ДО рефреша и получивший свой отказ ПОСЛЕ
его завершения, видит `inflight === null` и честно поднимает **второй** рефреш. Окно тут не
временное, а логическое — растягивание дедупа по таймеру его не закрывает. Плюс сокет
(`ws/socket.ts`) держал токен в замыкании `connectWs(token)` и переподключался по бэкоффу тем же
мёртвым токеном, своего рефреша не имея.

**Фикс — клиентский, четыре части** (бэкенд не тронут):

1. **Refresh-first** ([lib/jwt.ts](../mobile/src/lib/jwt.ts) + [api/client.ts](../mobile/src/api/client.ts)).
   Локальное чтение `exp` из JWT без проверки подписи — клиентская эвристика «имеет ли смысл идти
   в сеть с этим токеном», не безопасность. Токен, протухший или протухающий в ближайшую минуту,
   обновляется ДО отправки. Возврат из фона — главный поставщик всплесков (access живёт 30 минут,
   телефон лежит в кармане часами), поэтому там же появился слушатель `AppState 'active'` →
   `ensureFreshAccess()` в [store/auth.ts](../mobile/src/store/auth.ts), рядом с холодно-стартовым
   revive, а не третьим путём оживления.
2. **Пост-рефреш грация вместо второго рефреша.** Счётчик `tokenGeneration` растёт на каждой
   установке access; запрос запоминает поколение перед отправкой. 401 с чужим поколением = ответ
   прошлой эпохи → переиграть актуальным токеном и НЕ звать рефреш. Второй рефреш убран **по
   построению**, а не по таймауту. То же в `apiForm` (там цена 401 — повторная заливка фото).
3. **WS.** `connectWs` принимает не снимок токена, а пару функций (`current` / `ensureFresh`):
   переподключение читает токен из стора в момент попытки и чинит его тем же одиночным полётом,
   что REST. Бэкофф и правило «настоящая смерть сессии приходит из REST» не тронуты.
4. **Контракты B-07/B-08 сохранены**: `/auth/refresh` по-прежнему единственным вызовом через
   `postNoAuth` (без рекурсии), `refreshTokens` имеет ровно один call-site внутри `refreshOnce`,
   досинхрон согласия через `/users/me` на месте. Опережающий рефреш после транзиентного отказа
   уходит в 30-секундную паузу — иначе на сломанной сети каждый запрос ждал бы два таймаута
   вместо одного.

**Тесты** (jest, 177 зелёных): пакет параллельных 401 → ровно один поход за рефрешем; 401 после
завершённого рефреша → переигрывание без второго рефреша; истёкший `exp` → рефреш ДО первого
запроса (ни одного 401 на пути); транзиент на опережающем рефреше не блокирует запрос; сеть/5xx на
рефреше не разлогинивает; мёртвая сессия разлогинивает ровно один раз; возврат из фона с мёртвым
токеном чинится одним рефрешем, с живым — не ходит в сеть вовсе; разбор `exp` (включая «не
прочитали» → ведём себя как раньше).

**Тип:** 🐞 баг. **Гейты:** не требуются (багфикс без поведенческих изменений контракта).
**Прод:** OTA — правка целиком в JS.
## B-80 🐞 — шторка вещи: нет размера и кнопка «В гардероб» предлагается второй раз (2026-08-29)

Две правки одного экрана — детальной шторки вещи, — поэтому одной записью. Общего у них то, что
обе про ПРАВДУ в шторке: в первом случае её не хватало, во втором она была выдумана клиентом.

### 1. «В шторке вещи нет размера»

**Симптом (словами владельца).** «Если ткнуть на карточку шмотки в избранном или в профиле юзера,
в открывшейся шторке нет размера шмотки — надо добавить».

**Корень — два РАЗНЫХ, хотя симптом один.**

- **Избранное:** контракт `FavoriteItemRead` (`schemas/favorite.py`) не нёс размера ВООБЩЕ. Поле
  никогда не заводили: D-52 добавил `size` в карточку ленты и в `ItemRead`, а избранное осталось со
  своим набором полей. Человек видел размер на свайпе, сохранял вещь — и в избранном главный для
  одежды параметр исчезал.
- **Чужой профиль:** здесь ожидалось, что правка не нужна — вещи отдаются как `FeedItemRead`, а
  там `size` есть с самого начала. Оказалось, что поле в схеме есть, а ручка `GET /users/{id}/items`
  (`api/users.py`) его просто НЕ ЗАПОЛНЯЛА, и `size` молча уезжал как `null`. Дефолтное значение
  поля скрывало пропуск: ни ruff, ни mypy, ни тесты про это ничего сказать не могли.

**Фикс.** `FavoriteItemRead.size: ItemSize | None` + проброс через `FavoriteItemView` из
`favorite_service.list_favorites`; одна строка `size=item.size` в `public_user_items`. `None`
остаётся значащим — «вещь безразмерная либо размер не указали», выдумывать его нельзя.

### 2. «Добавить в гардероб можно дважды»

**Симптом (словами владельца).** «Открыл карточку избранного — добавил в гардероб — закрыл карточку
— открыл ещё раз и опять можешь добавить в гардероб».

**Корень.** Данным вреда не было: `wardrobe_service.add_feed_item` идемпотентен партиал-юником
`uq_wardrobe_user_feed_item`, повтор возвращает ту же строку и даже не ставит вторую задачу
bg-removal. Врал ИНТЕРФЕЙС: состояние «уже добавлено» жило локальным `useState` в шторке и умирало
вместе с её закрытием, потому что сервер про это состояние ничего не говорил. Человеку предлагали
сделать работу, которую он уже сделал, — и по ответу сервера отличить одно от другого было нечем.

**Фикс.** `FavoriteItemRead.in_wardrobe: bool` — правда с сервера. Считается ОДНИМ запросом на
страницу (`wardrobe_service.feed_items_in_wardrobe`: `user_id = … AND item_id IN (…) AND
source_type = 'FEED_ITEM'`), а не подзапросом на элемент: список избранного открывается целиком.
Предикат намеренно повторяет тот самый партиал-юник, который делает запись идемпотентной, — читать
«уже добавлено» надо ровно по нему, иначе ответ разойдётся с поведением записи. Пустая страница
запроса не делает вовсе; выключенный `WARDROBE_ENABLED` — тоже (роутер `/wardrobe` в этом режиме
отвечает 404, кнопки на клиенте нет).

**Чего НЕ сделано и почему.** Поля `in_wardrobe` НЕТ в `FeedItemRead`. Проверено по мобильному
коду: шторка чужого профиля (`ItemPreviewSheet.tsx`) «В гардероб» не предлагает вовсе — строка
живёт только в `FavoriteDetailSheet`. Значит заводить поле в контракте ленты не за чем, а лишний
поход в `wardrobe_items` на каждое открытие ленты — это плата на самом горячем экране продукта.

**Тесты.** Размер в ответе избранного (заполненный и `null` — оба отличимы); размер в ответе
`GET /users/{id}/items`; `in_wardrobe` false до добавления → true после реального
`POST /wardrobe/items/from-feed`, и на соседней вещи по-прежнему false; чужой гардероб на мой ответ
не влияет; лента: перехватчик `before_cursor_execute` ловит все SQL запроса `GET /items/feed` и
проверяет, что НИ ОДИН не упоминает `wardrobe_items` (шкаф у человека при этом непустой — иначе
тест прошёл бы на пустой выборке), плюс `in_wardrobe` отсутствует в теле ответа.

**Тип:** 🐞 баг + доп. поля контракта. **Гейты:** не требуются (поведение продукта не меняется,
экономика не затронута). **Прод:** правка бэкенда — едет ближайшим деплоем; мобильная половина
(показ размера + чтение `in_wardrobe` вместо локального стейта) уезжает OTA, зеркалит контракт.

**Мобильная половина (OTA).** Размер: решение «показывать ли бейдж» вынесено в
`lib/itemText.sizeChipLabel` — одна точка правды на три поверхности (карточка ленты и обе шторки),
раньше правило жило только в разметке карточки. Пустой размер = бейджа нет вовсе, не прочерк; поле
зеркалится НЕОБЯЗАТЕЛЬНЫМ (`size?`), потому что OTA доезжает до людей раньше деплоя бэка, и ответ
без поля не должен рисовать пустой чип. Бейдж — существующий чип шторки, первым в ряду фактов:
ровно как на свайп-карточке, второго визуального языка для размера не заводим. Гардероб:
`useState savedToWardrobe` перестал быть носителем факта и стал тем, чем должен быть —
оптимистичным откликом на тап (`justSavedToWardrobe`); постоянное состояние берётся из
`item.in_wardrobe`. Правило сложения серверного и оптимистичного вынесено в
`components/favorites/wardrobeRow.ts` под тест: `hidden` перебивает всё, `saving` перебивает
`saved`, серверный факт и оптимистичный — ИЛИ (иначе список, ещё не знающий о добавлении, стирал бы
действие под пальцем), `undefined` от старого бэка = как раньше. Строка «уже в гардеробе» остаётся
на месте, но перестаёт быть `Pressable`: спрятать её значило бы на повторном открытии не сказать
про вещь ничего, а disabled-кнопка с `accessibilityRole="button"` врала скринридеру.
`FavoritesScreen` чинит свой снимок списка колбэком `onSavedToWardrobe` — из него шторку и
открывают повторно. Тесты (jest): размер при наличии/`null`/`undefined`; «в гардеробе» с сервера
без локального флага (переоткрытие шторки); оптимистичный отклик до перечитывания списка; `hidden`
при 404 / выключенном флаге / недоступной вещи.

**Осталось (нужен гейт, не делали).** `ImportFavoritesSheet` несёт тот же класс «состояние умирает
со шторкой» (локальный `added: Set`), но там `in_wardrobe` в лоб ломает счётчик «Готово · N» — он
считает добавления ЭТОЙ сессии. Развести «уже там» и «только что добавил» — продуктовое решение.

## B-81 🐞 — образ дня пересобирался в тот же день, если донести вещь в шкаф (2026-08-29)

**Симптом (словами владельца).** «Зашёл в гардероб — увидел сообщение, что все возможные дневные
образы уже собрались — добавил шмотку в гардероб — образ вдруг автоматом начал собираться — так не
должно быть».

**Корень.** Правило «не повторяем состав две недели» (`daily_look_service._shown_combos`) отвечает
пустым слейтом с флагом `rotation_exhausted`, когда все составы из шкафа уже показывали. Но само
это РЕШЕНИЕ нигде не фиксировалось и жило ровно до конца HTTP-запроса. Асимметрия: у собранного
образа есть строка в `looks`, и «слейт на сегодня уже есть» читается по ней; у отказа строки нет —
значит следующий запрос считает всё заново. Добавленная вещь даёт подбору свежий состав, и открытие
гардероба через минуту собирает образ задним числом. Хуже: каждый созданный образ дня ставит
платную отрисовку на модели у зарубежного провайдера — то есть добавление вещи не просто отменяло
сегодняшнее решение, а покупало на него рендер.

**Фикс.** Колонка `users.daily_look_exhausted_on` (Date, nullable; миграция
`c4f2a9d18e07`). Пишется в `daily_look_service.slate()` в момент отказа по ротации; гард в начале
той же функции — сразу за проверкой «слейт на сегодня уже собран» и ДО подбора — возвращает
`Slate([], False, rotation_exhausted=True)`, если отметка совпала с датой запроса.

Почему именно так:

- **Дата, а не булев флаг.** Заморозка обязана отпускать на следующие сутки, и со сравнением дат
  для этого не нужен ни воркер, ни ночная чистка: завтра `on_date` просто перестанет совпадать. Тот
  же приём, что у соседнего `daily_look_revealed_on` (D-120).
- **Не строка-метка в `looks`.** Пустая строка образа дня отвечала бы «слейт есть» на
  `_existing`, поехала бы в ленту как карточка без вещей и попала бы в историю ротации пустым
  составом. Отказ — свойство ЧЕЛОВЕКА-НА-ДЕНЬ, а не образ.
- **Идемпотентно и без гонок.** Запись идёт под уже существующим `pg_advisory_xact_lock` слейта,
  той же транзакцией, что коммитит роутер: два одновременных открытия дают одну отметку. Повтор в
  тот же день до записи не доходит — его снимает гард.
- **Переживает рестарт** — это БД, а не память процесса.
- **Бэкфилла нет.** NULL — рабочее значение «сегодня решения ещё не было»; в день выката все
  аккаунты считаются нерешёнными, и первый же запрос слейта решает честно.

**Чего НЕ заморожено — и это половина фикса.** `variety_short` (шкаф собирает меньше двух разных
образов) тоже отдаёт пустой слейт, но означает ПРОТИВОПОЛОЖНОЕ: пустой экран прямо зовёт «добавь
ещё пару вещей» (`mobile/src/components/wardrobe/dailyEmpty.ts`, ветка `variety`). Заморозь этот
ответ — и призыв станет ложью: человек сделает ровно то, о чём просили, и не получит ничего до
полуночи. Отметка ставится ТОЛЬКО на исчерпание ротации.

Формулировка владельца сверена с текстами пустых состояний: «все возможные дневные образы уже
собрались» — это ветка `rotation` («Все сочетания из этих вещей мы уже показывали на днях — не
хочется повторяться»), а не `variety` («из твоих вещей собирается один комплект») и не `deficit`.

**Тесты.** Исчерпали ротацию → слейт пуст → добавили вещь → повторный запрос в тот же день
по-прежнему пуст, `rotation_exhausted` держится, строки в `looks` на сегодня не появилось и
отрисовка не поставлена (счётчик очереди не вырос). Отметка сдвинута во вчера → образ собирается,
флаг гаснет (заморозка не вечная). Обратный случай: бедный шкаф → `variety_short`, отметка в БД
осталась NULL, добавленная вещь приводит к образу В ТОТ ЖЕ ДЕНЬ.

**Тип:** 🐞 баг (лечит и лишний расход на отрисовку). **Гейты:** не требуются — правило «не
повторяем состав» и порог входа фичи не менялись, чинится только их долговечность в течение суток.
**Прод:** правка бэкенда + миграция (`alembic upgrade head`), едет ближайшим деплоем; OTA не
требует — клиент уже умеет читать `rotation_exhausted`.

## B-82 🐞 — моргание при перелистывании фото в карточке ленты (2026-08-29)

**Симптом (словами владельца).** «Смена фоток в карточке ленты с каким-то морганием сделана».

**Корень — `recyclingKey`, собранный из вещи И НОМЕРА КАДРА.** Все четыре листалки фото
(`SwipeCard`, `FavoriteDetailSheet`, `ItemPreviewSheet`, `DealItemSheet`) писали
`recyclingKey={`${item.id}-${idx}`}`. Но `recyclingKey` в expo-image — не React-ключ и не
идентификатор картинки: его смена означает «вьюху отдали ДРУГОЙ вещи, сотри содержимое, не
показывай чужой кадр». Нативная реализация делает буквально это:

- `ios/ImageView.swift:66` — `if oldValue != nil && recyclingKey != oldValue { sdImageView.image = nil; placeholderImage = nil }`
- `android/.../ExpoImageViewWrapper.kt:149` → `clearViewBeforeChangingSource`, применяется на `:497` как `recycleView() + clear()`
- дока пропа (`Image.types.d.ts:227`): «Changing this prop resets the image view content to blank or a placeholder before loading»

То есть на КАЖДОМ тапе вьюха сначала гасла в фон карточки, и уже с фона новый кадр проявлялся за
`transition` 180 мс. Прогрев кэша тут не помогал и помочь не мог: кадр был скачан и раскодирован,
его просто стирали перед показом. Перемонтирования при этом не было — дека ключует карточки по
`item.id`, а `needsToReattach` в RNGH на смене индекса возвращает false; искать причину в React
было бесполезно, она жила в нативном пропе.

**Фикс.** `lib/photoPager.photoRecyclingKey(itemId, variant?)` — ключ идентифицирует ВЕЩЬ, номера
кадра в аргументах нет и быть не может. Без очистки обе платформы делают настоящий кросс-фейд
старого кадра в новый (iOS — `UIView.transition`, Android — две вьюхи внахлёст,
`ExpoImageViewWrapper.kt:307–333`): фона между кадрами не видно вообще. Ресайкл между РАЗНЫМИ
вещами (шторки — синглтоны) продолжает работать, там очистка обязательна. `variant` разводит фото
вещи и результат примерки в `FavoriteDetailSheet`: перетекание вещи в надетую вещь читается как
глюк — то же решение, что уже принято в `TryOnSheet`. `transition` 180 мс не трогали: это `dur.d1`
дизайн-системы, багом была не длительность, а гашение в фон. Жест свайпа деки, `PinchZoom`, сигнал
`onZoom` и предзагрузка соседних кадров не затронуты.

**Тесты** (jest). Компоненты этот прогон не рендерит, поэтому «не перемонтируется» заперто двумя
замками: свойством ключа (у функции нет аргумента-кадра — листание физически не может его изменить)
и проверкой всех четырёх call-site'ов (каждый берёт ключ из хелпера; ни в одном выражении
`recyclingKey` нет `idx`/`index`; разбор скобок проверен отдельным мета-тестом, чтобы «не найдено»
не означало «замок сломался»). Замок мутационно проверен: возврат `SwipeCard` к старой форме роняет
его.

**Тип:** 🐞 баг. **Гейты:** impeccable (HARD RULE #3) — approve, кросс-фейд между соседними кадрами
одной вещи оставлен, нового языка движения не заводили. **Прод:** OTA — правка целиком в JS.

## B-83 🐞 — шторка вещи из чужого профиля: пустота снизу и нет «В гардероб» (2026-08-29)

**Симптом (словами владельца).** «Из профиля шторка открывается слишком сильно (видно пустое
пространство) + нет возможности добавить в гардероб как из избранного».

Две правки одного экрана — `components/items/ItemPreviewSheet.tsx`, шторки вещи из ЧУЖОГО
публичного профиля, — поэтому одной записью. Общее у них то, что обе про расхождение с шторкой
избранного: одна и та же вещь показывалась по-разному и предлагала разное.

### 1. Шторка открывается на 88% независимо от содержимого

**Корень.** `snapPoints={['88%']}` + `enableDynamicSizing={false}`. Высота была НАЗНАЧЕНА, а не
выведена, и совпадала с высотой шторки избранного — при том что контента здесь заметно меньше:
нет карты самовывоза (B-55), нет строки хозяйки (в профиле хозяйки она бессмысленна), нет входа в
примерку и её дисклеймеров. Под кнопками оставалось ровно то пустое место, о котором и написал
владелец.

**Почему не «просто включить динамику».** `enableDynamicSizing={false}` тут стоял НАМЕРЕННО, и его
история записана в самом файле: баг владельца 2026-07-17 «шторка уходит в потолок» (чинили в
`FavoriteDetailSheet`). В gorhom v5 динамический размер не ЗАМЕНЯЕТ `snapPoints`, а ДОБАВЛЯЕТ к ним
ещё один snap по высоте контента — их становится два, и драг тянул всю шторку выше потолка вместо
скролла внутри.

**Фикс.** Лечится не выключением динамики, а снятием `snapPoints`. Проверено по установленной
версии (`@gorhom/bottom-sheet` 5.2.14, `src/hooks/useAnimatedDetents.ts`): без `snapPoints` список
детентов стартует пустым, и единственный собранный detent — это
`containerHeight − min(contentHeight + handleHeight, maxDynamicContentSize)`. Один snap → тянуть
некуда; контент выше потолка упирается в него и скроллится внутри. Проп `maxDynamicContentSize` в
этой версии есть (`components/bottomSheet/types.d.ts:154`, дефолт = высота контейнера), потолок
поставлен в `Math.round(height * 0.88)` — ровно прежние 88%, но теперь это ПОТОЛОК, а не высота.
`enableDynamicSizing` проставлен явно, хотя в v5 он и так `true` по умолчанию: смысл всего блока не
должен держаться на чужом дефолте, тем более что вчера тут стояло обратное значение.

**Шторку избранного не трогали.** Там контент длинный (карта, примерка, строка хозяйки), 90%
оправданы, и менять её — отдельный разговор.

### 2. «В гардероб» из профиля не предлагался

**Корень.** Строка `D-66` жила только в `FavoriteDetailSheet`. B-80 это зафиксировал и на этом
основании отдельно записал, что поля `in_wardrobe` в `FeedItemRead` НЕТ и заводить его не за чем.
Владелец отменил посылку: кнопка нужна и здесь. Причина того решения при этом осталась в силе и
соблюдена — лента не платит за признак, которым не пользуется.

**Фикс, бэкенд.** `FeedItemRead.in_wardrobe: bool | None = None` — признак ТРЁХЗНАЧНЫЙ. `None` = «не
считали», и это не «нет»: так и приезжает ЛЕНТА (`GET /items/feed`), где строки «В гардероб» нет, а
лишний поход в `wardrobe_items` — плата на самом горячем экране продукта. Заполняет поле ровно та
ручка, где строка есть: `GET /users/{id}/items` (`api/users.py`), ОДНИМ запросом на страницу через
уже существующий `wardrobe_service.feed_items_in_wardrobe` — тем же приёмом и тем же предикатом
партиал-юника `uq_wardrobe_user_feed_item`, что в избранном (читать «уже добавлено» надо ровно по
тому уникальному индексу, который делает запись идемпотентной). Выключенный `WARDROBE_ENABLED` →
не считаем вовсе и оставляем `None`: роутер `/wardrobe/*` в этом режиме отвечает 404 целиком, и
`False` было бы утверждением о факте, которого мы не проверяли. Пустая страница запроса не делает.
Миграции не нужны — новых колонок нет, только чтение.

**Фикс, мобилка (OTA).** Правило состояния строки НЕ копировали. `components/favorites/wardrobeRow.ts`
переехал в `components/wardrobe/wardrobeRow.ts` и обслуживает обе шторки; обобщение ровно одно —
`inWardrobe` принимает ещё и `null` («сервер не считал»), которое ведёт себя как `undefined` от
старого бэка, то есть как «не добавлено». Соврать «уже в гардеробе» страшнее, чем предложить
добавить повторно: добавление идемпотентно, а ложное «в гардеробе» прячет действие насовсем. Сам
РЕНДЕР строки тоже стал общим — `components/wardrobe/WardrobeSaveRow.tsx`, — и `FavoriteDetailSheet`
теперь рисует её тем же компонентом: копия разметки во второй шторке была бы вторым визуальным
языком для одного смысла, а разъехались бы они молча. Гейт «что примет from-feed» остался одной
таблицей в `lib/wardrobe.ts`: у `FeedItem` поля `state` нет, но ручка профиля отдаёт только ACTIVE,
а ACTIVE в терминах избранного — ровно `available`; этот перевод назван константой
`PUBLIC_PROFILE_ITEM_STATE`, а не зашит как `true` в шторке. Перенесены и все отработанные ветки:
404 от `from-feed` («вещь увели, пока шторку разглядывали») гасит строку и говорит «Эту вещь уже
забрали» вместо дословного «Вещь не найдена» про карточку перед глазами; `PublicProfileScreen`
чинит свой снимок списка колбэком `onSavedToWardrobe` — из него шторку и открывают повторно, без
этого повторное открытие снова звало бы добавить (ровно баг B-80 на втором экране).

**Порядок блоков.** Строка встала туда же, где стоит в избранном: после фактов о вещи, перед
действиями. С «Хочу забрать» она не конкурирует — развязка идёт по стилю, а не по порядку:
сохранение это нейтральный утопленный ряд (`surfaceSunk`), заявка — заполненная кнопка.

**Тесты.** Бэкенд: `in_wardrobe` в ответе профиля false до добавления → true после настоящего
`POST /wardrobe/items/from-feed`, соседняя вещь остаётся false, чужой гардероб на мой ответ не
влияет; перехватом SQL (`before_cursor_execute`) проверено, что страница профиля из четырёх вещей
трогает `wardrobe_items` РОВНО ОДИН раз, а при выключенном флаге — ни разу и поле приезжает `None`;
прежний замок на ленту сохранён и уточнён — ни один SQL запроса `/items/feed` не упоминает гардероб,
а поле в ответе пустое. Мобилка (jest): `null` ведёт себя как «не знаем», а оптимистичный отклик
поверх него работает; для профильной шторки отдельно заперты переоткрытие (факт с сервера БЕЗ
локального флага), оптимистичный отклик до перечитывания списка, 404-гонка и выключенный флаг; плюс
замок «одна строка на обе шторки» — обе берут состояние из `wardrobeRowState` и рисуют
`WardrobeSaveRow`, а подписей строки в самих шторках нет (появились — значит разметку скопировали).

**Тип:** 🐞 баг + доп. поле контракта. **Гейты:** `ux-researcher` — approve по месту строки, по
неконкуренции с «Хочу забрать» и по динамической высоте, с требованием ручной проверки драга на
двух краях контента (самая короткая вещь без чипов и самая длинная на экране SE-класса); impeccable
(HARD RULE #3) — общий компонент вместо копии, второго визуального языка для одного смысла не
заводим. **Прод:** бэкенд едет ближайшим деплоем; мобильная половина уезжает OTA и до деплоя бэка
видит `undefined` — то есть ведёт себя как раньше.

## B-84 🐞 — изъяны вещи не доезжали до шторки, из которой оформляют заявку (2026-08-30)

**Найдено** разбором гейтов 2026-08-29/30 (не жалобой — симптом молчаливый).

**Симптом.** Человек листает ленту, видит под фото теги изъянов («катышки», «есть пятно») и
приписку о состоянии, свайпает вправо. Возвращается к вещи из избранного, открывает шторку,
жмёт «Хочу забрать» — и делает это с экрана, где про изъяны не сказано ни слова.

**Корень.** Контракт `FavoriteItemRead` (`schemas/favorite.py`) не нёс `defect_flags` и
`condition_note` ВООБЩЕ. Тот же класс пропуска, что B-80 с размером: B-05 завёл теги изъянов в
карточке ленты (`FeedItemRead`) и в `ItemRead`, а избранное осталось со своим набором полей.
Молча — потому что отсутствующее поле нечем поймать: ни ruff, ни mypy, ни тесты про поле, которого
нет в схеме, ничего сказать не могут.

Цена выше косметической. D-54 построен на предположении, что получатель видит изъяны ДО того, как
вещь уходит из ленты и под неё резервируется цена: «Хочу забрать» создаёт `Deal(REQUESTED)` +
`Item → PENDING_ACCEPTANCE` и включает овер-коммит-гард (D-97), а на принятии отдающим встаёт
`HOLD`. Шторка избранного — один из двух экранов, где эта кнопка живёт, и единственный, где
предположение не выполнялось.

**Фикс.** `FavoriteItemRead.defect_flags: list[str] = []` + `condition_note: str | None = None`,
проброс через `FavoriteItemView` из `favorite_service.list_favorites`. В БД колонка nullable
(NULL = «модерация тегов не ставила»), наружу всегда список — как в `FeedItemRead`: клиенту хватает
«пусто/непусто», ветку на `null` он не пишет. Пустой список — это ответ «изъянов не нашли», а не
пропуск; выдумывать вещи изъяны нельзя ровно так же, как нельзя их скрывать.

**Про шторку сделки — проверено, правка НЕ нужна.** `DealItemSheet` тянет вещь целиком через
`GET /items/{id}` → `ItemRead`, а там оба поля есть с B-05. Заодно всплыло СОСЕДНЕЕ, отдельное:
для получателя эта ручка отвечает 404 с момента заявки (вещь уже не `ACTIVE`, а видимость
не-ACTIVE вещи — только владельцу, IDOR-гард Sprint 2), и шторка честно деградирует до одного
кадра из строки списка. Это не пробел контракта, а пробел ВИДИМОСТИ, и чинить его надо не
довеском полей, а решением «пускать ли сторон сделки к своей вещи» — с гейтом, отдельно. На
решение о заявке это не влияет: к моменту открытия шторки сделки заявка уже подана, а решают её
в ленте и в избранном, где изъяны теперь есть.

**Контракт для мобильного зеркала** (`GET /favorites`, дополнение к существующим полям):

| поле | тип | значение |
| --- | --- | --- |
| `defect_flags` | `string[]` | всегда массив, `[]` = изъянов не нашли. Значения — тот же whitelist, что в ленте |
| `condition_note` | `string \| null` | приписка о состоянии, `null` = её нет |

Зеркалить НЕОБЯЗАТЕЛЬНЫМИ (`defect_flags?`, `condition_note?`): OTA доезжает до людей раньше
деплоя бэка, и ответ без полей не должен рисовать пустой блок изъянов.

**Тесты.** Изъяны приходят в ответе избранного (теги + приписка); NULL в колонке приезжает пустым
списком и отличим от заполненного; вещь с тегами, но без приписки — теги есть, `condition_note`
`null` (два поля независимы).

**Тип:** 🐞 баг + доп. поля контракта. **Гейты:** не требуются — экономика не тронута, поведение
не меняется, добавляется недостающая правда. **Прод:** бэкенд едет ближайшим деплоем; показ
изъянов в шторке — мобильная половина, уезжает OTA.

**Мобильная половина (OTA).** Блок изъянов вынесен в общий `components/items/ItemDefects` (правило
«показывать или молчать» — в `defectsBlock.ts`, под тестом) и вставлен в ТРИ шторки: избранного,
вещи из чужого профиля, сделки. Место одно и то же — сразу после ряда фактов и ДО действия:
изъяны обязаны быть прочитаны раньше, чем заявка займёт баллы. В профильной шторке и в сделке
данные приезжали и раньше и просто не рисовались; в избранном зеркало полей сделано
НЕОБЯЗАТЕЛЬНЫМ — OTA доезжает раньше деплоя бэка, отсутствие поля = блока нет вовсе (не пустого:
шторки раскладывают контент через `gap`).

Цвета из ленты дословно перенести нельзя, и это единственное отступление: в `SwipeCard` чип изъяна
— `rgba(0,0,0,0.32)` ПОВЕРХ ФОТО, а на светлой шторке та же заливка даёт серую пилюлю с белым
текстом ≈2.5:1 при норме 4.5. Перенесено ОТНОШЕНИЕ («чип изъяна — самый контрастный сосед в ряду
фактов»): заливка `ink`, текст белый, 14:1. Красный не взят намеренно — `danger` занят
деструктивом (D-63), а «катышки» это факт, а не приговор. Геометрия и шрифт — из ленты один в
один; примечание в шторке не обрезается (в ленте одна строка — там нет места).



## B-85 🐞 — вещи удалённого участника продолжали отдаваться (2026-08-30)

**Найдено** разбором гейтов 2026-08-29/30. Дыра этого класса уже была записана в D-45 («BA нашёл:
`delete_account` не закрывает ACTIVE-вещи») и закрыта 2026-07-13 — но закрыта наполовину.

**Симптом.** Под надгробием «Участник удалён» на публичном профиле висит сетка кликабельных
карточек, а в шапке — счётчик вещей. Забрать их невозможно в принципе: владелец больше не войдёт
(403 в `deps` по `deleted_at`), принять заявку некому — заявитель досидел бы до T1c-таймаута, всё
это время держа резерв цены (D-97).

**Корень — не там, где кажется.** `GET /users/{id}/items` фильтрует по `owner_id` +
`status == ACTIVE` и про `deleted_at` не знает; `GET /users/{id}/public` так же считает
`items_count`. Но само по себе это не создавало бы вещей: `delete_account` открытые вещи владельца
закрывает (`REJECTED`, «Владелец удалил аккаунт»), а живая сделка удаление вообще блокирует
(409 — иначе оборвался бы холд контрагента).

Корень в том, что **это разовая подчистка в момент удаления, а не инвариант**, и ручка читает
данные так, будто инвариант есть. Мимо подчистки проходят три вещи:

1. **Бэклог.** Все, кто удалился ДО правки 2026-07-13, остались с ACTIVE-вещами в базе; для них
   `delete_account` уже не отработает (идемпотентный ранний выход по `deleted_at`).
2. **`moderator_restore_item`** (D-103). Снятая модератором вещь уже `REJECTED`, то есть
   терминальна, и удаление аккаунта её не трогает намеренно. Обратный ход модератора возвращал её
   в ленту — без хозяйки.
3. **Гонка.** Публикация, закоммиченная в окне между проверкой токена и `UPDATE`'ом удаления.

**Фикс — в двух местах, по разным причинам.**

- **Чтение** (`api/users.py`): удалённый аккаунт → `/items` отдаёт `[]`, `items_count` = 0 (без
  запроса). Профиль остаётся надгробием — D-33 держит `rating`/`deal_count` как прошлую репутацию,
  404 здесь был бы регрессией. Обе ручки правятся вместе: разъедься они, и в шапке стояло бы
  «3 вещи» над пустой сеткой.
- **Запись** (`deal_service.moderator_restore_item`): восстановление вещи, чья хозяйка удалилась,
  теперь 422 `owner_deleted`. Это единственный живой (не бэклог, не гонка) путь появления
  ACTIVE-вещи без владельца — его закрываем у источника.

**Экономику не трогали, и это сознательно.** `delete_account` оставлен как есть: он уже отдаёт 409
на живой сделке, поэтому замороженных баллов на вещах удаляющегося быть не может, и ни одна правка
не понадобилась. Идея «дозакрывать ACTIVE-вещи существующим удалённым» (бэклог, п. 1) — это
разовая миграция данных по проду, а не код; выносится отдельно и требует проверки, не висит ли на
такой вещи `Deal(REQUESTED)`, поданный уже после удаления хозяйки. Молча снимать вещь со сделкой
нельзя: журнал append-only (D-07), холд обязан разморозиться штатным путём.

**Осталось (отдельным заходом, не делали).** Свайп-лента и `GET /items/{id}` про `deleted_at` тоже
не знают. Сейчас они защищены той же подчисткой при удалении, то есть ровно настолько же, насколько
была защищена ручка профиля. Правка там — это клауза в `base_where` самого горячего запроса
продукта (и, через `deck_scope`, в скоупе снапшота колоды): цена и риск другого порядка, чем
`return []` на профиле, поэтому мерять и делать это надо отдельно, а не попутно.

**Тесты.** Удалённый участник с тремя ACTIVE-вещами: `/items` пуст, `items_count` = 0, надгробие на
месте; живой участник отдаёт свои три ровно как раньше (PENDING-черновик по-прежнему вне списка);
восстановление снятой вещи после удаления хозяйки — 422 `owner_deleted`, вещь остаётся `REJECTED`.
Прежние замки удаления аккаунта (409 на живой сделке, закрытие открытых вещей, идемпотентность)
прогнаны без изменений.

**Тип:** 🐞 баг. **Гейты:** не требуются — экономика не тронута, продуктовых решений не принято
(закрытие бэклога и фильтр в ленте вынесены, а не изобретены). **Прод:** правка бэкенда, едет
ближайшим деплоем; мобильная половина не нужна — клиент рисует `data={items ?? []}`, и пустой
список сам убирает сетку из-под надгробия.

### Хвосты закрыты (2026-08-30)

Оба пункта, вынесенных выше, сделаны: клауза в ленте и разовый скрипт на бэклог.

**Лента, колода и карточка теперь фильтруют сами.** В `base_where` (`api/items.py`) добавлено
`~account_service.owner_deleted_clause(Item.owner_id)`. Хелпер живёт рядом с самим удалением
(`services/account_service.py`) — вместе с константой причины и билдерами UPDATE'ов, потому что
разъехаться этим четырём вещам нельзя.

Форма — `NOT EXISTS`, и это меряли, а не угадывали. Планировщик сворачивает её в анти-джойн по
`users_pkey`: один индексный зонд на КАЖДУЮ уже отобранную строку, без второго прохода по `items`,
без сортировки и без джойна на страницу. Ведущий индекс ленты (`ix_items_feed_score_active`)
остаётся ведущим — форма плана не меняется вовсе, добавляется ровно один узел.

Стенд: отдельная база из тех же моделей, 300 000 вещей / 20 000 юзеров (0.5% удалённых) / 40
районов, у смотрящего 400 левых свайпов, 200 избранного, 40 блокировок; `VACUUM ANALYZE`; запрос
— страница 1 ранжированной ленты, скомпилированная из тех же выражений, что и в коде.

```
ДО                                              ПОСЛЕ
Limit                          buffers=77       Limit                          buffers=137
 └ Nested Loop → categories                      └ Nested Loop → categories
   └ Anti Join → user_blocks                       └ Anti Join → user_blocks
     └ Anti Join → favorites                         └ Anti Join → favorites
       └ Anti Join → swipe_lefts                       └ Anti Join → swipe_lefts
         └ Index Scan items                              └ Anti Join → users_pkey   ← новый
           ix_items_feed_score_active                      (loops=20, buffers=60)
           (Index Cond: district='D1')                     └ Index Scan items
                                                             ix_items_feed_score_active
Execution Time (7 прогонов, мс)                            (Index Cond: district='D1')
0.64 0.80 0.68 0.54 0.42 0.48 0.23              0.44 0.71 0.62 0.31 0.63 0.56 0.56
```

Разницы во времени нет — она внутри разброса. Цена клаузы = 60 buffer-hits на страницу из 20
карточек, то есть три страницы кэша на карточку. **Миграция не понадобилась:** зонд идёт по
первичному ключу `users`, отдельный индекс тут нечего ускорять.

Колода наследует это бесплатно и обязана была: `deck_scope = list(base_where)` копируется ДО
всех legacy-довесков, поэтому клауза попадает и в кандидат-пул (`_candidates`), и в ε-выборку, и
в гидрацию (`_hydrate`). Проверено с обоих концов §5: вещь, чей владелец ушёл ПОСЛЕ сборки,
остаётся в LIST-снапшоте, но на страницу не выходит (как любая умершая вещь, добор дотягивает
следующим id), а свежая сборка не берёт её и в кандидаты. Без этого лента и кэш разошлись бы, и
карточка призрака доезжала бы до экрана из Valkey уже после того, как исчезла из ленты.

`GET /items/{id}` правится в паре с лентой (`_may_read_foreign_item`): карточка достижима по
прямой ссылке из ленты, избранного и чужого профиля, так что фильтра в ленте мало. Ответ — 404,
не 403: ветки видимости обязаны быть снаружи неразличимы, это и был Sprint-2-фикс IDOR'а.
Проверка стоит только на ПУБЛИЧНОЙ ветке (вещь ACTIVE) — почему не на всех, см. B-87.

**Бэклог — скрипт, а не миграция.** `app/scripts/close_orphan_items.py`, по образцу
`backfill_neuro`: запускает владелец руками из терминала контейнера, сначала с `--estimate`.

```
python -m app.scripts.close_orphan_items --estimate    # что нашлось, ноль записей
python -m app.scripts.close_orphan_items               # закрыть безопасные
```

Alembic-ревизия применилась бы автоматически на деплое, одинаково везде и без глаз — а тут правка
чужих пользовательских данных, у части которых сбоку висит журнал баллов. Поэтому руками.

Ищет он не только ACTIVE, и это осознанно: живая сделка переводит вещь в
PENDING_ACCEPTANCE/RESERVED, поэтому у ACTIVE-вещи живой сделки не бывает по построению — при
выборке «только ACTIVE» опасное ведро, ради которого всё и затевалось, оказалось бы пустым
всегда. Скан идёт по тому же набору статусов, который закрывает `delete_account`.

Дальше вещи делятся надвое. **Безопасные** (живой сделки нет) закрываются ТЕМ ЖЕ кодом, что и при
штатном удалении: общий билдер `retire_items_stmt` + общая константа причины `OWNER_DELETED_REASON`
+ `unpin_geo_stmt` (приватная точка самовывоза снимается только с закрываемых). **Опасные**
(`Deal` в живом статусе) не трогаются ничем и печатаются списком: id вещи и её статус, id сделки и
её статус, получатель, сколько у него реально заморожено (Σ HOLD по этой сделке — считается тем же
способом, что и «заморожено» в профиле) и, для REQUESTED, сколько занято резервом цены (D-97:
холда ещё нет, но овер-коммит-гард цену держит, и «заморожено 0» прочиталось бы как «можно
закрывать»). Решение по ним — за человеком: журнал append-only (D-07), холд обязан разморозиться
штатным путём, а не пропасть вместе со статусом вещи.

Идемпотентность: закрытая вещь получает терминальный REJECTED и в выборку больше не попадает, так
что повторный прогон находит ноль безопасных и печатает тот же опасный список. В журнал баллов
скрипт не пишет ни строки.

**Попутно нашлось: `terminal_at` не проставлялся при удалении аккаунта.** Закрытие вещей идёт
массовым `update()`, а слушатель `models/lifecycle.py` сидит на `before_flush` и видит только
ORM-присваивания — то есть на этом пути не срабатывал вовсе, вопреки собственному комментарию в
`delete_account` («terminal_at stamped by the lifecycle listener»). Якорь оставался NULL, а
`purge_item_photos` берёт строки строго по `terminal_at IS NOT NULL`: фото вещей удалившегося
аккаунта не покрывались ретеншном НИКОГДА. Тот же класс промаха, что уже ловили с гардеробом
(security-review 2026-08-19). Чинится одной строкой в общем билдере — и штатный путь, и скрипт
теперь ставят якорь явно.

**Осталось (не делали, отдельным решением).** `POST /items/{id}/request` про `deleted_at` не
знает: заявку по ACTIVE-вещи призрака можно подать по устаревшему дип-линку, минуя и ленту, и
карточку. После прогона скрипта такие вещи остаются только от гонки публикации в окне удаления,
то есть поверхность почти нулевая; но это правка ПИШУЩЕГО пути сделки, у которой сбоку D-97, и
делать её попутно к read-фиксу неправильно.

**Тесты.** Лента не отдаёт вещи ушедшего владельца, живой владелец отдаёт свои ровно как раньше;
карточка той же вещи до удаления 200, после — 404 `not_found`; колода не отдаёт такую вещь ни из
живого снапшота, ни из свежей сборки; скрипт закрывает безопасные (статус, причина, `terminal_at`,
снятая точка), опасную не трогает и перечисляет с суммой заморозки, баланс получателя не двигается,
повторный прогон — ноль изменений и тот же список; `--estimate` не пишет ничего; `terminal_at`
проверяется и на штатном `delete_account`.

## B-86 🐞 — чужой профиль: сетевая ошибка выдавалась за «нечего отдать», грид обрывался на 20 (2026-08-30)

**Симптом.** Владелец: «если у человека 50 вещей — их всех не будет видно в профиле». Рядом —
находка обоих гейтов: `.catch(() => setItems([]))` превращал таймаут, 500 и обрыв связи в текст
«Пока нечего отдать», то есть приложение сообщало про ДРУГОГО человека факт, которого не знает.
Тот же класс лжи стоял и на самом профиле: `.catch(() => setNotFound(true))` выдавал сбой сети за
«участник скрыл профиль».

**Фикс.** Три состояния грида разведены правилом `profileGridState` (`screens/profile/profileItems.ts`,
под тестом): скелетоны по форме `FeedCard` / «Не получилось загрузить» + «Проверь связь и попробуй
ещё раз.» + «Повторить» / честная пустота через `EmptyState`. Текст ошибки — тот же, что в «Моих
вещах»: одна поломка, один текст. На профиле 404 отделён от транспорта (`status: 0`). Шапка
получила СВОЁ состояние: пока профиля нет — заглушка, а не подставленное «Без имени», которое
мигало на экране, где решается доверие.

Догрузка: `onEndReached` с порогом 0.6 (карточки высокие, у самого дна был бы рывок), отсечки на
рефах — `onEndReached` стреляет пачкой за импульс скролла, и `setState` не успевает; конец списка
определяется по КОРОТКОЙ странице, а не по пустой (на один запрос меньше); дубли отсекаются по id
(offset-пагинация: пока листаешь, хозяйка снимает вещь, и вторая страница сдвигается); поколение
списка обесценивает страницу, если его успели перезагрузить; ошибка догрузки молчит — грид
остаётся, следующий скролл попробует снова. Заголовок секции стал «Отдаёт сейчас · N» из
`items_count`, который приезжал с сервера и не читался вовсе; счётчик берёт максимум из «сказал
сервер» и «показано», чтобы вещь, добавленная между двумя запросами, не дала «· 20» над 21
карточкой.

**Тип:** 🐞 баг. **Гейты:** impeccable (HARD RULE #3) — approve по состояниям и копирайту.
**Прод:** OTA, правка целиком в JS.

## B-87 🐞 — участник сделки не мог прочитать вещь, которую забирает (2026-08-30)

**Найдено** при разборе B-84 (изъяны не доезжали до шторки заявки) — оказалось, что до шторки
получателя не доезжало вообще ничего.

**Симптом.** Получатель нажал «Хочу забрать», открыл свою сделку — и шторка вырождается в одну
строку без единого факта о вещи: ни размера, ни состояния, ни изъянов, ни фото сверх обложки.
Ровно там, где человек договаривается о встрече ради этой вещи.

**Корень.** `GET /items/{id}` с IDOR-фикса Sprint 2 отдаёт не-ACTIVE вещь ТОЛЬКО владельцу. А
«Хочу забрать» немедленно уводит вещь из ACTIVE (`PENDING_ACCEPTANCE`, дальше `RESERVED`,
дальше `HANDED_OVER`) — то есть собственная заявка получателя и закрывала ему карточку. Правило
писалось против перебора чужих id и про сделки не знало: тогда их ещё не было.

**Решение владельца:** сторона сделки вправе читать вещь этой сделки.

**Как сделано.** Ветвление вынесено в `_may_read_foreign_item` (`api/items.py`), доступ даёт
`deal_service.is_item_deal_party` — giver или receiver сделки по этой вещи. Предикат
специально совпадает с `uq_deal_live_item` (partial unique по `item_id WHERE status <> CANCELLED`):
у вещи есть ровно ОДИН такой слот, поэтому это поиск по уникальному частичному индексу, а не скан.

Почему это не щель:

- **Право даёт сделка, а не интерес.** Лайк/избранное не годится: свайп вправо ничего не
  резервирует и ничего не обещает (D-18) — это закладка. Иначе «любой, кто когда-то лайкнул»
  получил бы окно в чужую не-ACTIVE вещь.
- **Отменённая сделка права не даёт** (`status <> CANCELLED`). Иначе схема «попросить и отменить»
  выдавала бы бессрочный доступ за один тап.
- **404, а не 403** — как и во всех ветках этой ручки. Различимый ответ и есть та утечка, которую
  закрывал Sprint-2-фикс: по 403 чужие id перебираются ничуть не хуже, чем по 200.
- **WITHDRAWN по-прежнему 404 всем**, включая владелицу, — правило не тронуто.
- **Owner-only мета не расширена.** Получателю по-прежнему выскабливаются `resubmits_left`,
  `suggested_group`/`suggested_category_key`, `mismatch_kind`, `photo_issues`,
  `rejected_reason_code`, `clarify_options` — гейт расширен по КРУГУ ЛИЦ, не по набору полей.
  Точных координат в `ItemRead` нет вовсе (B-55: только обфусцированный круг).

**Границу с B-85 держим намеренно.** Фильтр «владелец удалён» стоит на ПУБЛИЧНОЙ ветке (вещь
ACTIVE) и на ветку сторон сделки не распространяется: вещь внутри моей сделки — часть моей
истории и обязана остаться читаемой мне, даже если хозяйка ушла между заявкой и передачей.
Пересечься ветки не могут: живая сделка держит вещь вне ACTIVE.

**Тесты.** Получатель читает вещь своей сделки в трёх состояниях (REQUESTED/PENDING_ACCEPTANCE,
AGREED/RESERVED, COMPLETED/HANDED_OVER), владелец — как раньше; посторонний и участник отменённой
сделки получают 404; сторона завершённой сделки читает вещь и после удаления хозяйки. Прежний
`test_get_item_scopes_visibility` прогнан без изменений.

**Тип:** 🐞 баг. **Гейты:** не требуются — экономика не тронута, правило доступа задано владельцем.
**Прод:** правка бэкенда, едет ближайшим деплоем; мобильная половина уже запрашивает вещь и просто
получала 404.

## B-88 ✅ 🎨 — редизайн карточки вещи в гриде чужого профиля (2026-08-30)

**Повод.** Разбор `impeccable` дал экрану **19/40 (Poor)** и показал, что почти вся потеря сидит в
одном файле: `FeedCard` создан 26 июня — до `Img`, до haptics-грамматики, до перехода гридов на
кант вместо тени — и с тех пор не эволюционировал ни разу. Спека утверждена владельцем целиком.

**Что было не так (числа на 390dp).** Фото 169×126.8 — это **55.7%** высоты карточки, у соседнего
грида того же назначения (`ImportFavoritesSheet`) при том же footprint — 90%. Ратио 4:3 на одежде
вырезает из портретного кадра центральную полосу: у ростового снимка нет ни головы, ни обуви.
Внутренняя ширина меты 141pt, а «р. 44» + «почти новое» чипами просят ~150 — два факта не влезали
в строку уже вдвоём и уезжали в 2-3 ряда. Высоту выравнивали ДВА механизма, и оба оставляли
пустоту: `flex: 1` — полосу `surface` под короткой карточкой, `minHeight: 42` — дыру под
однословным названием (а названия от нейромодерации именно такие: «Джинсы», «Пальто»). Плюс два
`fontWeight` — единственные во всём мобильном коде, то есть вся сетка рендерилась системным
SF Pro / Roboto посреди экрана, набранного Golos.

**Стало.** Кадр 4:5 (прецедент `ImportFavoritesSheet`) — фото 169×211.3, **76.7%** карточки.
Рисуется через `Img` (expo-image): blurhash уже приезжал в `photo_blurhashes` (D-64) и не
использовался, а общий кэш снимает вторую закачку того же фото при открытии шторки; `recyclingKey`
— из `photoRecyclingKey(item.id)` (B-82, без номера кадра). Чипы заменены одной строкой
«р. 44 · почти новое» (13pt `muted`, 5.76:1 — AA), собранной новым `itemFactsLine` из существующих
`sizeChipLabel` + `conditionLabel`. Гарнитура — `font.*`. Материал — `radius.lg` + волосяная рамка
без тени (как `LooksScreen` 08-26; сетки одинаковых карточек с тенью — прямой Don't в DESIGN.md).
Press-отклик `opacity 0.9` + `haptics.tick`. `accessibilityLabel` = «Джинсы, размер 44, почти
новое» (для озвучки размер разворачивается словом: «р. 44» скринридер читает как «эр точка») +
hint «Откроет карточку вещи». `minHeight` и `flex: 1` сняты — форма «кадр фиксированного ратио +
строка + строка» даёт равные высоты по построению; `cell: { flex: 1, maxWidth: '50%' }` в экране
не тронут, нечётный хвост работает как работал.

**Чип «рядом» убран и в шапку НЕ поднят.** `distance_bucket` считается от района СМОТРЯЩЕГО,
поэтому в профиле он одинаков на всех вещах — двадцать повторов одного факта. Поднять его в шапку
не дал сам контракт: район вещи правится поштучно (`PATCH /items/{id}/geo`), шапка рисуется раньше
списка, а `neighbor` возвращается ещё и когда у зрителя района нет вовсе — то есть «рядом»
показалось бы каждому безрайонному как факт о хозяйке.

**`FeedCardSkeleton` перевыпущен** под новую форму и берёт ратио и высоты строк из констант
карточки, а резервы домножает на `PixelRatio.getFontScale()`: иначе при системном шрифте 130%
заглушка оказывалась ниже содержимого ровно там, где стоит, чтобы грид не дёргался. Пилюля баллов
не возвращена (owner, 2026-07-16).

**Тесты.** `mobile/src/components/feed/__tests__/feedCard.test.ts` (17): строка фактов во всех
комбинациях, незнакомое состояние молча выпадает, озвучка размера словом; ассертами по исходнику
заперты отсутствие `fontWeight` и сырого `Image`, ключ ресайкла из хелпера, blurhash, ратио 0.8,
отсутствие резерва и чипа расстояния, press+haptics, зависимость скелетона от констант карточки.

**Пере-оценка impeccable: 31/40 (Good)** против 19/40; когнитивная нагрузка — 1 провал из 8 против 4.

**Тип:** 🎨 визуал. **Гейты:** HARD RULE #3 (`impeccable`, register product) — прогнан до и после.
**Прод:** только JS, едет OTA.

## B-89 ✅ 🐞 — шторка импорта в гардероб забывала добавленное (2026-08-30)

**Симптом (владелец).** Добавил вещь из «Понравившегося» в гардероб, закрыл шторку, открыл снова —
вещь опять предлагает себя добавить.

**Причина — та же, что в B-80:** галочка «добавлено» жила в локальном `added: Set` и умирала вместе
со шторкой. Серверный признак `in_wardrobe` (B-80) уже приезжал, но подставить его вместо галочки
было нельзя: счётчик «Готово · N» считает добавления ТЕКУЩЕЙ сессии и сразу показал бы «Готово · 12».

**Решение (утверждено владельцем).** На открытии в списке нет того, что в шкафу уже лежит; всё,
добавленное при этой открытой шторке, остаётся на месте с галочкой до закрытия. Фильтр
(`favoriteImportCandidates` в `lib/wardrobe` — там же, где таблица «что видно и что тапается»)
применяется ОДИН раз, к ответу сервера: пересчёт на каждом рендере убирал бы вещь из-под пальца
сразу после добавления. `in_wardrobe !== true`, а не `!in_wardrobe`: поле необязательное (OTA
доезжает раньше деплоя), `undefined` = «сервер не сказал», ведём себя как раньше.

**Побочно.** «Пусто» стало значить два разных состояния, и человеку, который всё лайкнутое уже
перенёс, прежний текст «Лайкни что-нибудь в ленте» врал про его же работу (тот же класс, что B-86).
Добавлена вторая формулировка: «Всё, что ты лайкнула, уже в гардеробе. Лайкни что-нибудь ещё, и оно
появится здесь.»

**Осталось.** Сетевой отказ `getFavorites` по-прежнему показывает «Пока пусто» — доредизайнное
поведение того же класса, что B-86; отдельной правкой.

**Тип:** 🐞 баг. **Гейты:** не требуются. **Прод:** только JS, едет OTA.

## B-90 🐞 — в шторке избранного не переключались фото: сервер отдавал один кадр (2026-08-30)

**Найдено** владельцем 2026-08-30. Проверено на деве: у вещи 3 фото в БД, лента и
`GET /users/{id}/items` отдают 3, `GET /favorites` — 1.

**Симптом.** В шторке избранного «не работает переключатель фотографий». Выглядит как поломка
жеста, а на самом деле переключать было нечего.

**Корень — на бэке, одна строка.** `api/favorites.py` собирал ответ как
`photos=[storage.url(v.photo_keys[0])] if v.photo_keys else []`, хотя `favorite_service` отдаёт в
`photo_keys` ВСЕ ключи (`list(item.photos)`) — обрезка стояла ровно на выходе, уже после того как
данные были на руках.

Дальше это множится на устройство клиента: **список избранного и шторка едят ОДИН И ТОТ ЖЕ
объект**, отдельного запроса за вещью шторка не делает. Значит обрезка «для превью в списке» была
обрезкой в шторке. А шторка (`FavoriteDetailSheet`) рисует полоску сегментов и зоны тапа ровно как
дека — и при единственном кадре полоска по контракту `SegmentBar` не рисуется ВОВСЕ. Человек видел
фото без полоски и читал это как «переключателя тут нет», а не как «кадр один».

**Фикс.** `photos=[storage.url(k) for k in v.photo_keys]` — паритет с лентой (B-14) и с
`/users/{id}/items`.

**Цена — ноль, и это проверено, а не предположено.** Ключи вещей лежат под префиксом `items/`,
который входит в `_PUBLIC_PREFIXES` (`services/storage.py`), поэтому `S3StorageProvider.url()`
уходит в ветку `is_public_key` и просто склеивает `f"{public_base}/{key}"` — без
`generate_presigned_url`, то есть без подписи и без вызова boto. Лишние кадры на странице
избранного не стоят ни запроса в S3, ни запроса в БД: `photo_keys` и раньше приезжали целиком.

**Тесты.** Ответ `/favorites` несёт столько же кадров, сколько у вещи в БД, и в том же порядке
(обложка обязана остаться обложкой); вещь без фото отдаёт пустой массив — это ответ «фото нет», а
не пропущенное поле.

**Тип:** 🐞 баг. **Гейты:** не требуются — контракт не меняется (поле то же, тип тот же), правится
усечение данных. **Прод:** правка бэкенда, едет ближайшим деплоем; мобильная половина не нужна —
шторка уже умеет несколько кадров и ждала их.

## B-91 ✅ 🐞 — прогон гейтов 2026-08-30: находки и починка (бэкенд)

**Что это.** Плановый прогон HARD RULE #5 (`tester` + `security-reviewer`, четыре линии
параллельно по разным участкам) плюс отдельная линия «что сломается на проде у живых юзеров».
Все находки перепроверены владельцем руками до починки — правилу «ложное срабатывание дороже
пропуска» следовали буквально. Ниже — только бэкенд-половина; мобильные и операционные пункты
той же линии живут своими записями.

### HIGH-1 — ночной пересчёт профиля вкуса шёл МИМО мастер-флага

Слова `feed_signals_enabled` в `workers/feed_signals.py` не было **вовсе**, а крон
`recompute_taste_profiles` зарегистрирован в `workers/worker.py` безусловно.

Дырявило это ровно наполовину и именно в юридически значимую сторону. За флагом стояла труба C —
запись сырья. А пересчёт берёт исходники **из других мест**: `favorites`, `deals` и
`wardrobe_items` наполняются продуктом независимо от сбора сигналов и существуют всегда. То есть
при выключенном флаге — а он и есть единственный предохранитель D-127 до появления текста в
политике — сервис каждую ночь строил пер-юзерный профиль вкуса **каждому**.

**Фикс:** ранний выход из `recompute_taste_profiles` при выключенном флаге, с нулевой сводкой той
же формы. **Хвост, записанный явно:** вместе с агрегацией останавливается и ретеншн уже
записанного сырья (оба шага живут в одной джобе) — если флаг когда-то включали, остаток сносить
руками (`purge_item_interactions(days=0)`). Ставить ретеншн выше самого гейта нельзя: пересчёт из
внешних источников — это и есть то, что флаг обязан останавливать.

**Тест:** при OFF ни строки `user_category_taste` даже при готовом сырье И завершённой сделке;
тот же вход при ON профиль создаёт (иначе тест был бы зелёным по любой причине).

### HIGH-2 — из петли не удалялось НИЧЕГО при удалении аккаунта

`_opted_users_subq()` был голым `select(User.id)`, а его докстринг обещал, что «удаление аккаунта
чистит и так, CASCADE». Обещание ложное: удаление у нас **мягкое** (`account_service` ставит
`deleted_at`, строка `users` остаётся), поэтому `ondelete="CASCADE"` на `item_interactions`,
`user_category_taste` и `favorites` не срабатывает **никогда**. В `workers/retention.py` этих трёх
таблиц не было вовсе — ноль упоминаний.

Итог до правки: сырьё, инферированный профиль вкуса и список сохранённых вещей ушедшего человека
жили бессрочно, а ночной крон профиль ещё и обновлял. Ровно тот же класс промаха, что уже ловили
с гардеробом (security review 2026-08-19).

**Фикс, две половины.** (а) `_opted_users_subq()` сужена до живых — и, поскольку `recompute_taste`
первым шагом сносит агрегат всех, кого в охвате нет, профиль ушедшего умирает на **первом же**
ночном прогоне, без ожидания grace. (б) Новый проход `retention.purge_deleted_user_signals`
уносит сырьё, агрегат и закладки — grace тот же, что у псевдонимизации телефона и гардероба (30
дней: пока `/auth/reactivate` может вернуть аккаунт, его лента неприкосновенна), батчами в цикле,
как `purge_item_interactions` (эта таблица — будущая крупнейшая в проекте, одиночный DELETE тут
образцом не годится). Порядок в сутках сложился сам и верный: ретеншн в 03:00, пересчёт в 03:20.

**Тесты:** удалённый → после прогона ноль строк в трёх таблицах; живой сосед не задет; grace
соблюдён; повторный прогон идемпотентен; батч меньше объёма гоняет цикл несколько раз. Плюс новый
проход добавлен в `test_run_retention_actually_invokes_every_pass` — иначе отвязать его от крона
можно было бы молча.

### HIGH-3 — бэкфилл слал за рубеж фото вещей удалённых аккаунтов

У фазы 2 (`_own_filter`) гейт согласия был с самого начала, у фазы 1 (`_item_filter`) — только
статус и предикат меты, и больше ничего. При этом вещи ушедших живут в ACTIVE (ради этого написан
соседний `close_orphan_items.py`), а по политике удаление аккаунта = отзыв согласия.

Оговорка в шапке скрипта («фото ленты УЖЕ уходили тому же провайдеру при модерации, D-05») тоже
покрывает не всех: у юзера без `trans_border_consent` зарубежная модерация не бежала, и
ретро-прогон стал бы для него **первой** трансграничной передачей.

**Фикс:** в фазу 1 добавлены `~owner_deleted_clause(Item.owner_id)` и симметричный фазе 2 гейт
`trans_border_consent` владельца. Форма — коррелированный EXISTS, а не join: у фазы 1 два
call-site (счётчик `--estimate` и выборка строк), оба ходят по голому `Item`.

**Тест:** на `--estimate` (ноль живых вызовов) вещи ушедшего и вещи несогласившегося в кандидаты
не попадают; боевой прогон трогает ровно вещь живого владельца с согласием.

### B-85, хвост в ПИШУЩЕМ пути (подтверждён тремя независимыми линиями)

Читающие ручки B-85 закрыл, пишущие — нет.

- `favorite_service.list_favorites` джойнил `User`, но `deleted_at` не читал — вещь ушедшей
  хозяйки висела в избранном как `available`, с живой кнопкой «Хочу забрать». Теперь `gone`.
  Именно `gone`, а не исчезновение строки: карточку сохранил человек, молча испарившееся
  избранное читается как баг приложения; это ровно тот исход, к которому приводит штатный путь
  (`delete_account` закрывает открытые вещи в REJECTED).
- `deal_service.request` не проверял, жив ли владелец. Заявка создавалась, вещь уходила в
  PENDING_ACCEPTANCE (то есть из ленты у **всех**), цена резервировалась овер-коммит-гардом
  (D-97), и заявитель досиживал до T1c-таймаута ради гарантированного отказа — принять было
  некому. Теперь 409 `owner_unavailable` («Хозяйка вещи больше не в приложении»). 409, а не 404:
  вещь существует и человек её только что видел.
- `swipe_service.list_missed` («Пропущенные») — та же дыра, фильтр только по статусу. Показ такой
  карточки был тупиком в обе стороны: вернуть в ленту нельзя (лента фильтрует), забрать нельзя.

`swipe_service.reclaim` намеренно **не** трогали: из списка вещь пропала, значит из UI до него не
дойти, а прямой вызов лишь снимает свой же `SwipeLeft`.

### MEDIUM — код входа не маскировался в теле ошибки SMS-шлюза

`sms_service._mask` чистил только НОМЕР. Код входа лежит прямо в теле запроса
(`payload.text` у flashcall/voice и «Код для входа в SWAP: NNNNNN» у SMS-фолбэка), шлюзы штатно
возвращают присланное тело в теле ошибки, строка лога срабатывает на **любой** не-200, а логи
выдаются наружу админской ручкой `/admin/logs/dump`. Внутри жизни кода это готовый путь к захвату
аккаунта по чужому номеру.

**Фикс:** `_mask(body, phone, code)` — код тоже в `***`. Перемаскировать не боимся: шесть цифр, и
если та же шестёрка встретится в id запроса, потеря информативности лога дешевле утечки. Пустой
`code` не подставляем (`str.replace("", ...)` порвал бы строку). **Тест** воспроизводит эхо
буквально (обработчик возвращает 400 с телом запроса) и проверен на регресс: без фикса код
попадает в лог дважды.

### MEDIUM — ответ модератора не писался в админский журнал

`POST /admin/feedback/{id}/reply` не писал `AdminAuditLog`, хотя все соседние необратимые действия
пишут (бан, takedown, снятие фото из чужого чата, выдача доступа к посевному). Обратимым ответ
кажется только на первый взгляд: строку в БД удалить можно, доставленное человеку сообщение — нет.
Единственным следом было авторство `FeedbackReply.author_id`, а оно обнуляется (`SET NULL`) при
удалении учётки модератора — то есть исчезает ровно в том случае, ради которого журнал заводился.

**Фикс:** новое значение enum `FEEDBACK_REPLIED` + миграция `f3c8b1d27a54`; запись делает сам
`feedback_service.add_reply` — там открыта транзакция вставки, а инвариант `audit_service` требует
того же коммита; роутер отдаёт только IP (единственное, что различает операторов при общем пароле
CRM, D-49). `reason` пустой намеренно: текст ответа живёт в `feedback_replies` со своим окном (180
дней), копия в журнал на 3 года молча удлинила бы хранение. **Тесты:** строка пишется с IP и
целью; неудачный ответ (404) не оставляет строки.

### Мелочи из отчётов

- `feedback_service.mark_read`: `user_id` добавлен в WHERE. Сейчас избыточно (владение проверено
  на объекте), но UPDATE шёл по одному `id` — любой рефакторинг, убирающий ранний `get`, молча
  сделал бы из этого кросс-тенантную запись.
- `api/feedback.py`: у `page` появилась ВЕРХНЯЯ граница (`le=20 000`). `?page=1e12` давал OFFSET за
  пределами bigint, asyncpg падал, и ошибка ввода приезжала человеку как 500. Соседние ручки
  (`/points/transactions`, `/admin/feedback`, `/users/{id}/items`) страдают тем же — **не тронуты
  этим прогоном**, отдельной правкой.
- `api/items.py`: в вычистку owner-only полей добавлен `rejected_reason` — свободный текст
  модератора. Вычищался только машинный `..._code`, а сам текст ехал стороне сделки как есть;
  держала его одна лишь машина состояний.
- `app/scripts/close_orphan_items.py`: между классификацией и UPDATE не было ни замка, ни
  перепроверки. Дописан анти-джойн по живым сделкам прямо в UPDATE (дешевле лока: перепроверяется
  в момент записи, стоит один индексный зонд, ускользнувшую вещь доберёт повторный прогон).
  Тест воспроизводит гонку детерминированно и проверен на регресс.
- Докстринги, обещавшие несуществующие защиты, переписаны по факту:
  `models/item_interaction.py` («удаление аккаунта = удаление сырья, CASCADE»),
  `models/user_category_taste.py` («живёт пока не отозвано согласие» — механизма отзыва в продукте
  нет с D-127), `services/feed_signal_service.py` («если есть opt-in»),
  `workers/feed_signals._opted_users_subq`. Это дороже опечатки: устаревший комментарий в этом
  проекте уже уводил гейт в неверную сторону (2026-08-21).

### Из линии «что сломается на проде»

- **`alembic/env.py`: нет `lock_timeout`.** `ALTER TABLE items ADD COLUMN` берёт ACCESS EXCLUSIVE и
  встаёт за любым идущим чтением самой горячей таблицы продукта, а за ним встаёт всё остальное:
  очередь блокировок не обгоняется. `docker/start-api.sh` идёт под `set -e`, поэтому упёршаяся
  миграция роняет контейнер и Coolify уходит в краш-петлю **без API**. Поставлены
  `lock_timeout = 3s` и `statement_timeout = 5min` (намеренно щедрый — он не должен срабатывать на
  здоровой миграции, иначе мы своими руками сделаем ту самую петлю; долгой ревизии поднимать его
  себе своей строкой). Падение по таймауту лечится повторным деплоем, стоящее приложение — ничем.
  Проверено прогоном всей цепочки на отдельной базе.
- **Блёрхеш на карточке чужого профиля был мёртв.** Редизайн (B-88) рисует размытую заглушку из
  `photo_blurhashes`, `FeedCard` живёт ровно в этом гриде, а `GET /users/{id}/items` поле не
  заполняла — дефолт `None`, на проде серый прямоугольник. Одна строка в роутере. Тот же класс
  промаха, что `size` в B-80.

**Тип:** 🐞 баг (+ ПД-минимизация). **Гейты:** `tester` + `security-reviewer` — это и есть их
прогон. **Прод:** правки бэкенда + миграция `f3c8b1d27a54`, едут ближайшим деплоем;
`./scripts/preflight.sh --backend` перед выкаткой (HARD RULE #4).


## B-92 ✅ 🐞 — онбординг показывался заново каждому, кто вышел и вернулся (2026-08-31)

**Источник — внешний QA.** PrimeTestLab, отчёт №6245: закрытое тестирование Google Play, Sharp
AQUOS R7 (Android 14, 1260×2730), сборка `0.1.0` (versionCode 4), окно 14–28 августа. Четыре
находки: M-01 (поиск категорий, → B-93), M-02 (пустое имя), M-03 (онбординг, здесь), M-04 (узкое
окно, → B-94). Критических нет, основной сценарий свопа не заблокирован.

**M-02 закрыт без правки** — вердикт гейта `voltagent-biz:ux-researcher`. Имя опционально по всей
системе сознательно: при регистрации не спрашивается, бэкенд превращает пустую строку в NULL
([users.py](../backend/app/api/users.py) `update_me`), у собеседника везде фолбэк «Без имени»
([DealChatScreen.tsx](../mobile/src/screens/deal/DealChatScreen.tsx), `profileItems.ts`,
`PartnerSheet`, `AcceptCard`). Запрет очистки при необязательности на входе ловил бы только тех,
кто сознательно ушёл в анонимность, — ровно не ту аудиторию, о которой беспокоится отчёт.

**Наблюдение (M-03):** пройти онбординг → «Выйти» → войти тем же номером → все четыре экрана
заново.

**Где в коде:** [auth.ts](../mobile/src/store/auth.ts) `signOut` дёргал
`useOnboarding.getState().reset()`, который стирает ключ `swap.onboarding.seen`
([onboarding.ts](../mobile/src/store/onboarding.ts)).

**Причина.** Сброс стоял там сознательно (комментарий: «телефон передают, аккаунт заводят
заново»), но был грубее задачи. Человека, который видит приложение впервые, ловит ДРУГАЯ
проверка — регистрация нового номера сбрасывает флаг в `setSession` по `is_new_user`, и она стоит
там с той же даты (owner-баг 2026-08-06). Сброс на выходе не добавлял защиты, зато бил по всем
остальным. **Шире, чем описано в отчёте:** онбординг повторялся не в отдельном сценарии, а у
каждого, кто разлогинился и вернулся, — всегда.

**Правка:** снята одна строка + комментарии в обоих сторах. Ключ на аккаунт
(`swap.onboarding.seen.<uid>` с миграцией легаси-флага), который предлагал гейт, не делался: он
даёт тот же результат ценой миграции, декодирования uid и удержания сплэша на чтение ключа.
Остаётся узкий край, записан в комментарий: существующий аккаунт входит на устройстве, где
онбординг прошёл кто-то другой, и не увидит его — но это не новичок, свой онбординг он видел там,
где регистрировался.

**Тесты:** новый [authOnboarding.test.ts](../mobile/src/store/__tests__/authOnboarding.test.ts) —
выход отметку не трогает, регистрация нового номера стирает, вход существующим не трогает.
Попытка «на всякий случай» вернуть сброс на выходе уронит первый тест.

**Гейты:** `voltagent-biz:ux-researcher` (HARD RULE #1, строка «UX-флоу: онбординг») — approve с
рекомендацией пер-аккаунтного ключа; реализован более узкий вариант, расхождение описано выше.
**Прод:** чистый JS → OTA.

## B-93 ✅ 🐞 — поиск категорий не переживал единственное число, и подсказки вели в тупик (2026-08-31)

**Наблюдение (внешний QA M-01):** «Отдать» → «Выбрать категорию» → ввести «платье» → «Ничего не
нашлось». По «Платья» находится и «Платья», и «Комбинезоны», и «Сарафаны», и «Детские платья и
юбки».

**Где в коде:** [CategoryPicker.tsx](../mobile/src/components/category/CategoryPicker.tsx) —
`norm(c.name).includes(q)`: подстрочное вхождение, а каталог назван во множественном числе целиком.
`'платья'.includes('платье')` = false.

**Хуже, чем одна находка.** Плейсхолдер поля сам предлагал «платье», а пустой экран советовал
«попробуй «куртка» или «сумка»» — категории называются «Куртки» и «Сумки», обе подсказки вели в
тот же тупик. То есть копирайт указывал ровно на слова, которых поиск не находил.

**Правка:** матчинг вынесен в чистый модуль
[categorySearch.ts](../mobile/src/lib/categorySearch.ts) — нормализация (ё→е, отсев однобуквенных
токенов: «и» из «Шарфы и платки» матчило пол-каталога), стеммер (срезает ОДНО самое длинное
окончание, если остаётся ≥3 букв), беглая гласная вторым вариантом стемма («платок» → «платк», а
не «плат» — иначе он вытаскивал «Платья»), двусторонний префиксный матч с порогом 3. Многословный
запрос — конъюнкция по токенам. Порог проверен полным перебором по реальному каталогу: все
однобуквенные запросы дают 0, двухбуквенные ≤4.

**Копирайт заперт вместе с поиском:** слова-примеры живут в том же модуле (`SEARCH_HINT_WORDS`),
тексты собираются из них, и тест требует, чтобы каждое что-то находило. Одно слово изменено:
«кубики» → «игрушка» в детском пустом экране (кубиков в каталоге нет вовсе, поиском это не
чинится). Остальные тексты байт-в-байт прежние.

**Тесты:** 30 в [categorySearch.test.ts](../mobile/src/lib/__tests__/categorySearch.test.ts),
фикстура сгенерирована из [category_service.py](../backend/app/services/category_service.py).
**Гейты:** нет (багфикс без смены контракта). **Прод:** чистый JS → OTA.

## B-94 ✅ 🐞 🎨 — вёрстка не переживала узкое окно: обрезанные подписи и наезжающие чипы (2026-08-31)

**Наблюдение (внешний QA M-04):** поворот телефона → лента в узкой колонке, заголовок «Лен…»,
подписи вкладок «Изб…»/«Проф…», плашка баллов наезжает на «Примерить».

**Диагноз в отчёте неточен.** Приложение залочено в портрет
([app.json](../mobile/app.json) `"orientation": "portrait"`, с 2026-06-26), и Android лок
соблюдает — он показывает нас письмом-в-конверте. Арифметика сходится точно: 1260×2730 при
density 3 = 420×910 dp; после поворота окно 910×420, портретная пропорция вписывается в высоту 420
→ **ширина ~194 dp**, вдвое уже обычного телефона. Чёрные поля по краям рисует ОС, нашей вёрсткой
они не лечатся и лечиться не должны. Отсюда практический вывод: менять ориентацию бессмысленно (и
это была бы нативная правка = новая сборка + ревью), чинить надо устойчивость вёрстки — а она
уезжает по OTA.

**Что ломалось на 194 dp** (каждый пункт считается из этого числа): шапка — 102 dp на кластер при
нужных ~104; таб-бар — 38.8 dp на слот при нужных ~53 для «Избранное»; чипы — две НЕЗАВИСИМЫЕ
абсолютные пилюли (`left: 14` и `right: 14`), каждая знала только свой край.

**Найдено сверх отчёта:**
- **кнопки «мимо»/«беру» уезжали за экран** (62 + 96 + 68 = 226 dp при окне 194) — это отказ
  главного действия ленты, а не косметика;
- тап-зона «Примерить» — константа 148 dp: на карточке 170 dp это 87 % верхней полосы, и
  перелистывание фото там переставало работать;
- **наезд чипов воспроизводится и в обычном портрете** — 360 dp при системном шрифте ×2 (потолка
  масштаба у текстов не было);
- `Dimensions.get('window')` на уровне модуля в `LooksScreen` и `ModelPicker`: снимок берётся один
  раз при старте и не меняется никогда — в узком окне лукбук раскладывал плитки по 187 dp в окне 194.

**Правка структурная, а не арифметическая.** Чипы баллов и «Примерить» — один ряд с
`space-between` ([SwipeCard.tsx](../mobile/src/components/feed/SwipeCard.tsx) и зеркально
`FavoriteDetailSheet`), `TryOnBadge` больше не позиционирует себя сам и получил `compact`
(иконка без слова). Наложение стало невозможным как класс. Пороги — в чистом модуле
[narrowLayout.ts](../mobile/src/lib/narrowLayout.ts): `NARROW_WINDOW_W = 300` (ниже самого узкого
живого портрета — iPhone SE 1 с его 320 dp, чтобы на реальных телефонах режим не включался
никогда), слот таб-бара 60 dp, потолок масштаба шрифта чипов 1.4.

**Тесты:** 23 в [narrowLayout.test.ts](../mobile/src/lib/__tests__/narrowLayout.test.ts), парами:
«на 320…430 dp значение ровно то, что стояло в стилях до правки» + «на 194 dp включается запасной
вариант». Прогон по массиву реальных ширин.

**Осталось непочиненным** (обе — полноэкранные оверлеи, в отчёте не фигурировали, переполняются
ниже ~280 dp): CTA в `EventAnnouncementHost` (`minWidth: 240`, в Yoga `minWidth` побеждает
`maxWidth` — нужна проводка ширины окна внутрь компонента) и `photoCard` в `SignatureMomentHost`
(`width: 200` при `paddingHorizontal` 40).

**Гейты:** `impeccable` (HARD RULE #3, режим `adapt`) + `mobile-design`. **Прод:** чистый JS → OTA.

## B-95 ✅ 🐞 — обработка фото держала event loop всего API (2026-09-01)

**Наблюдение (разбор прод-логов [log-audit-2026-09-01.md](log-audit-2026-09-01.md)):** не жалоба
пользователя, а находка ревью кода в ходе разбора провалов в логе API.

**Диагноз.** `process_image` ([images.py](../backend/app/services/images.py)) — Pillow целиком:
`verify` → decode → LANCZOS-ресайз → re-encode с `optimize`. На кадре в 8 МБ это десятки-сотни
миллисекунд, и все **13** точек вызова сидели внутри `async def` синхронно. То есть публикация
одной вещи (до 5 кадров) останавливала event loop процесса, а вместе с ним ленту у всех остальных.
Рядом в тех же путях так же синхронно работали `blurhash_for` и `probe_size`.

Показательно, что паттерн в проекте давно принят и применён у соседей:
[storage.py](../backend/app/services/storage.py) и
[bg_removal.py](../backend/app/services/bg_removal.py) завёрнуты в `asyncio.to_thread` с самого
начала. Забыли именно про картинки.

**Правка.** Две async-обёртки в `images.py`, сама логика обработки не тронута:
`process_image_async` для восьми точек, которым нужен только ресайз, и `process_image_full_async`
(`process_image` → `probe_size` → `blurhash_for` внутри ОДНОГО `to_thread`) для двух точек,
которым нужны ещё размеры и blurhash. Одним прыжком, а не тремя: считается всё по одним и тем же
байтам, разрывать нечего, а три пары переключений контекста ничего не выигрывают.

Затронуты: [users.py](../backend/app/api/users.py), [vision.py](../backend/app/api/vision.py),
[events.py](../backend/app/api/events.py), [tryon.py](../backend/app/api/tryon.py),
[wardrobe.py](../backend/app/api/wardrobe.py) ×2, [deals.py](../backend/app/api/deals.py),
[item_service.py](../backend/app/services/item_service.py),
[wardrobe_service.py](../backend/app/services/wardrobe_service.py) ×2 — последняя точка
(`add_feed_item`, снапшот кадра из ленты в шкаф) в исходный список не входила и найдена обходом.
Заодно исправлен комментарий в `wardrobe.py`, который обосновывал квоту загрузок утверждением
«ресайз держит весь event loop» — утверждение перестало быть верным.

**Тесты:** два в [test_images.py](../backend/tests/test_images.py). Первый ловит «обёртка
перестала уходить в поток» (сравнение `threading.get_ident()` внутри обработки с потоком цикла),
второй — «кто-то снова написал `process_image(...)` под `await`»: AST-обход всего `app/` падает на
вызове любой из трёх CPU-функций, чья непосредственная область — `async def`. Ловушка проверена
откатом `users.py` в синхронный вид: падает именно на этой строке.

**Гейты:** нет (рефакторинг без смены контракта). **Прод:** бэкенд.

## B-96 ✅ 🐞 — тумблер «вещи с историей» становился мёртвой ручкой при включении колоды (2026-09-01)

**Наблюдение (владелец):** «я думал, что свитч „показывать вещи с историей“ пропадёт, когда
флипнем деку». Не пропадёт: мобилка про серверный флаг не знает вовсе — канала для серверных
флагов у неё нет, `WARDROBE_ENABLED` и подобные впекаются в бандл через `EXPO_PUBLIC_*` на сборке.

**Диагноз.** FAIR-гейт живёт только в legacy-ветке `GET /items/feed`; колода растворяет FAIR в
сортировке и `include_worn` принимает и молча игнорирует
([items.py](../backend/app/api/items.py), [feed-deck-spec.md](architecture/feed-deck-spec.md) §4).
Это решение спеки, а не баг — баг в том, что ручка при этом остаётся на экране.

**Найдено сверх наблюдения — четыре призрака.** Скрыть строку было мало: `filterIncludeWorn`
считался активным фильтром в четырёх местах, и все они после скрытия показывали бы фильтр, которого
нет на экране и который нечем снять — точка на кнопке фильтров, полоска над лентой, ссылка
«Сбросить» в шапке шторки и пустое состояние «Пока пусто с такими фильтрами» (последнее ещё и
уводило бы в ложную причину пустоты: в колоде `include_worn` на выдачу не влияет вообще).

**Правка.** Бэк: поле `feed_worn_filter_supported` в `UserRead`
([schemas/user.py](../backend/app/schemas/user.py)), значение
`not feed_deck_enabled and feed_fair_blend_min > 0` читается ЖИВЫМ `get_settings()` в
[users.py](../backend/app/api/users.py) (образец — `require_wardrobe_enabled`). Едет в `/users/me`,
потому что мобилка дёргает её на каждом холодном старте: флип доезжает до людей за один запуск.
Имя от лица клиента («есть ли тут чем управлять»), а не от алгоритма — слово «колода» в контракт
не попадает, и в одно поле сведены оба случая мёртвой ручки (колода И `feed_fair_blend_min = 0`).
Форма позитивная: у старых бандлов `undefined !== false` → тумблер на месте, прежнее поведение.

Мобилка: правило вынесено в [wornFilter.ts](../mobile/src/lib/wornFilter.ts) одной функцией именно
потому, что видимость строки и учёт в «активных» — ОДИН факт; разъехавшись, они и дают призрака.
Значение фильтра при скрытии НЕ сбрасывается: флаг обратим, и после отката человек должен увидеть
свой прежний выбор.

**Тесты:** 12 в [feedFilterSheet.test.ts](../mobile/src/components/feed/__tests__/feedFilterSheet.test.ts)
+ тест на оба положения флага в [test_profile.py](../backend/tests/test_profile.py).
**Гейты:** нет (реализация решения владельца, контракт расширяется на одно необязательное поле).
**Прод:** бэкенд + **ОТА, обязательно ДО флипа флага** — иначе у необновившихся тумблер останется
мёртвым.

## B-97 ✅ 🐞 — ретенция обнуляла числитель штрафа, знаменатель рос вечно (2026-09-01)

**Наблюдение:** два исправных крона вместе портили данные ранжирования — ни один из них по
отдельности не выглядит сломанным, поэтому находка и не всплывала.

**Диагноз.** В 03:00 `cleanup_swipe_lefts` ([retention.py](../backend/app/workers/retention.py))
физически удаляет `swipe_lefts` старше 7 суток (416–719 строк за ночь), в 03:15
`heal_feed_counters` пересчитывает `Item.left_count` из уже обрезанной таблицы. А `Item.impressions`
не режется НИЧЕМ и копится вечно. Штраф за «мимо» считается как нижняя граница Уилсона по этой
дроби ([feed_ranking.py](../backend/app/services/feed_ranking.py)) — числитель раз в неделю
обнулялся, знаменатель рос. Вещь, которую все листают мимо, со временем сама всплывала наверх.

Косвенное подтверждение с прода: 3545 прогонов `recompute_feed_scores` за две недели и ровно
**5** случаев `auto_hidden > 0`. У автоскрытия два условия висят на одном числителе
(`left_count ≥ 8` и Уилсон ≥ 0.60) — обрезка сбрасывала оба разом.

**Правка.** Неперсональный аккумулятор `items.left_count_archived` (миграция
`e2a7c5d31f68`, Integer NOT NULL server_default `'0'`). Ретенция сворачивает удаляемое в агрегат
**одним стейтментом** — `DELETE ... RETURNING item_id` → агрегат → `UPDATE items` цепочкой CTE, а
не двумя шагами в транзакции: так агрегат считается ровно по тем строкам, которые этот же
стейтмент забрал, без окна между подсчётом и удалением. Heal считает
`left_count = left_count_archived + COUNT(живых)`.

Сроки хранения персональных строк НЕ трогали: `swipe_lefts` содержит `user_id`, семидневный
ретеншн там стоит осознанно.

**Проверено отдельно:** быстрый путь миграции подтверждён по `pg_attribute`
(`atthasmissing = t, attmissingval = {0}` — дефолт уехал в каталог, переписывания таблицы нет).
Живой инкремент на свайпе и `reclaim` с формулой согласуются: окно возврата 72 ч против ретенции
7 суток, поэтому архивной строки декремент достать не может по построению.

**Утраченная история не восстанавливается** — аккумулятор стартует с нуля, и примерно первую
неделю после выката дробь всё ещё занижена, дальше самовыправляется.

**Тесты:** 3 в [test_retention.py](../backend/tests/test_retention.py) — `left_count` не падает
после ретенции с heal, двойной прогон не удваивает аккумулятор, живой инкремент работает вместе с
ним. Зубастость проверена откатом heal-SQL: все три падают, `left_count` схлопывается 3→1 и 4→2 —
ровно продовый симптом.

**Найдено, но НЕ чинилось:** `favorite_count` уменьшается при чистке сигналов удалённых
участников, а `impressions` — нет. Та же болезнь, но мельче (только удалённые аккаунты) и толкает
вещи вниз, а не ломает фильтр. Отдельной задачей.

**Гейты:** нет (багфикс без смены контракта; экономика баллов не затронута). **Прод:** бэкенд +
миграция.

## B-98 ✅ 🐞 — фильтр маскировки секретов уничтожал access-строки вебхуков (2026-09-01)

**Наблюдение:** 55 блоков `--- Logging error ---` в прод-логе с 21.08 08:45:43 по 30.08 05:33:15,
каждый по 84–85 строк вместо одной строки доступа.

**Диагноз.** `_RedactSecrets.filter`
([logging_setup.py](../backend/app/core/logging_setup.py)) при обнаружении секрета схлопывал
`record.msg` в отформатированную строку и ОБНУЛЯЛ `record.args`. Обычным логгерам всё равно, а
`AccessFormatter` uvicorn распаковывает ровно пять аргументов и падал:
`ValueError: not enough values to unpack (expected 5, got 0)`.

Бьёт ровно по двум путям, где секрет и лежит в URL: `POST /billing/webhook/*` (платежи ЮKassa) и
`POST /tg/webhook/*` (бот). Сами запросы обрабатывались нормально, содержимое выживало внутри
мусорного блока — терялась ЗАПИСЬ В ACCESS-ПОТОКЕ, то есть ни один фильтр или график по
access-логу этих запросов не видел.

**Правка.** Маскируются сами аргументы с сохранением формы: `Mapping` пересобирается в dict с теми
же ключами, кортеж — в кортеж той же длины, не-строки (int статус-кода) отдаются как есть. Быстрый
путь «секрета в сообщении нет» сохранён — фильтр висит на каждой строке лога.

**Последний рубеж (сверх задачи).** После точечной маскировки запись перерендеривается; если
секрет всё ещё виден (приехал внутри не-строкового аргумента) ИЛИ рендер упал (секрет с `%` внутри
сбивает число подстановок), запись схлопывается по-старому. Утечка дороже потерянной формы.

**Тесты:** 6 в [test_log_redaction.py](../backend/tests/test_log_redaction.py). Ключевой
репродуцирует исходную поломку целиком: запись формы uvicorn прогоняется через фильтр и
форматируется НАСТОЯЩИМ `AccessFormatter` — без этого шага тест бесполезен, потому что обнуление
args само по себе ошибки не вызывает, падает именно форматтер.

**Гейты:** нет (багфикс). **Прод:** бэкенд.

## B-99 ✅ 🐞 — код SMS переживал отказ «недоставляемый номер» (2026-09-01)

**Наблюдение:** 25 срабатываний `phone_unroutable` за две недели, рядом столько же строк
`sigma send skipped: not a RU mobile`.

**Диагноз.** В `SmsService.request_code`
([sms_service.py](../backend/app/services/sms_service.py)) код пишется ДО попытки отправки, а
откат висит на `except SmsSendFailed`. `SmsUnroutablePhone` — **сиблинг** этого класса, оба прямые
наследники `AppError`, в родстве не состоят → веткой отката не ловился. Человек, промахнувшийся с
форматом номера, получал 400, провайдера не звали, доставки заведомо не было — а записанный код
продолжал жить, кулдаун 60 с был взведён и суточный лимит уменьшен. Следующая попытка с
ПРАВИЛЬНЫМ номером могла упереться в 429 вместо объяснения.

**Правка.** Отдельная ветка `except SmsUnroutablePhone` выше существующей: удалить код, `raise` без
изменений (наружу летит тот же 400 с тем же текстом, контракт не меняется). Узкая ветка поставлена
первой намеренно — если классы когда-нибудь сведут в иерархию, порядок станет значимым.

**Кулдаун и суточный кап СОХРАНЕНЫ намеренно** и это зафиксировано комментарием: оба ключа
пофоновые, исправленный номер — это другие ключи и человек ничего не теряет, а перебор по одному и
тому же недоставляемому номеру ими и должен тормозиться. Откат превратил бы ручку в лишённую
лимитов.

**Опровергнуто при перепроверке:** версия «в это упёрлась автоматика ревью Google Play» неверна —
31.08 в 18:16 с гугловских IP прошли и `request-code`, и `verify` по демо-номеру.

**Тесты:** 3 в [test_sms_service.py](../backend/tests/test_sms_service.py), из них отдельный
фиксирует намеренность сохранения лимитов. **Гейты:** нет. **Прод:** бэкенд.

## B-100 ✅ 🐞 — простой API нечем отличить от потери логов (2026-09-01)

**Наблюдение:** восемь окон полной тишины в логе API за 12 суток — 8.5 / 10.3 / 10.4 / 14.3 / 17.1
/ 17.2 / 36.2 / 45.1 минут. В те же минуты Postgres писал checkpoint каждые 5 минут, а воркер
крутил кроны без пауз.

**Диагноз — его нет, и это и есть баг.** Две версии оказались одинаково недоказуемы: «контейнер
замерзал» (но в шести окнах из восьми перезапуска не было, процесс отмерзал сам) и «потерялись
строки по пути promtail → Loki» (в пользу неё то, что в окно 27.08 попал штатный деплой ВМЕСТЕ с
собственным выводом alembic и graceful shutdown). Различить нечем: все регулярные строки в логе
API рождаются от ВХОДЯЩИХ запросов — `HEAD /health/deep` шлёт внешний UptimeRobot (1470 строк
`health ai:` = ровно 1470 строк `HEAD /health/deep`). Нет запросов — нет строк, и «сервис лёг»
выглядит идентично «строки не доехали».

**Правка.** Фоновая задача в lifespan [main.py](../backend/app/main.py): раз в минуту строка
`heartbeat uptime=<секунды>s` от логгера `swap.heartbeat`. Аптайм — процесса и по монотонным
часам, поэтому одна строка отвечает и на второй вопрос: сбросился → был перезапуск, продолжает
расти → перезапуска не было.

Теперь провал читается однозначно: heartbeat идёт → потеряна доставка логов; heartbeat оборвался →
встал процесс.

Реализация: интервал — приватная константа модуля, не поле `Settings` (у `Settings` нет
`env_prefix`, каждое новое поле — ещё одна переменная окружения, способная молча разъехаться между
ресурсами backend и worker); тестируемость через аргумент функции. `CancelledError` пробрасывается
явно — проглоченная отмена подвесила бы shutdown. Жалоба на упавший тик обёрнута в
`suppress(Exception)`: если сломан сам путь логирования, цикл обязан пережить и это. Цена — 1440
строк в сутки, около 100 КБ, названа в комментарии осознанной.

**На будущее:** API стартует одним процессом uvicorn без `--workers`, поэтому строка ровно одна в
минуту. Появятся воркеры — в строку надо добавить pid, иначе перемежающиеся тики с разным аптаймом
станут неоднозначны.

**Тесты:** 6 в [test_heartbeat.py](../backend/tests/test_heartbeat.py) — старт и снятие вместе с
приложением, формат строки под `fullmatch`, аптайм процесса, упавший тик не убивает цикл, сломанный
путь логирования не убивает цикл, отмена завершается штатно.

**Гейты:** нет (наблюдаемость). **Прод:** бэкенд.

## B-101 ✅ 🐞 — метрики колоды исчезали ровно в момент флипа (2026-09-01)

**Наблюдение:** решение о включении `FEED_DECK_ENABLED` принимается по строкам `feed-deck shadow:`
(205 штук за четыре дня). После флипа этот поток пропал бы: условие содержит `not deck_mode`, а в
боевой ветке ничего подобного не эмитится.

**Диагноз.** Остался бы только warning про Herfindahl > 0.60 — а он на нынешних размерах колоды
почти всегда ложный: 25 срабатываний, 20 из них на колодах ≤10 вещей, где высокая концентрация
неизбежна арифметически. Плюс `feed_signals_enabled` тоже выключен, то есть ни `deck_position`, ни
`explore` в базу не пишутся. Новый алгоритм поехал бы к людям вслепую.

**Правка.** Формат строки вынесен в `build_metrics_line`
([feed_deck.py](../backend/app/services/feed_deck.py)) — единственное место, где он живёт; строка
эмитится из `build_snapshot` ПОСЛЕ записи снапшота, чтобы `build_ms` покрывал и Valkey-шаг ровно
как в четырёхдневной shadow-выгрузке (иначе «до и после флипа» несравнимы). Shadow-ветка
([items.py](../backend/app/api/items.py)) гасит общую строку и печатает свою через ту же функцию,
поэтому на одну сборку строка всегда ровно одна.

```
бой:    feed-deck build: user=26 build_ms=19.1 herfindahl20=0.252 fair20=0.53 deck=19
shadow: feed-deck shadow: user=26 build_ms=19.1 overlap@20=19/19 herfindahl20=0.252 fair20=0.53 deck=19
```

`overlap@20` в боевую строку не попадает: она сравнивает колоду с legacy-выдачей, а в бою
legacy-запрос не выполняется. **Shadow-строка оставлена байт-в-байт прежней** — она крутится до
флипа, и менять её формат сейчас значило бы разорвать тот самый датасет, по которому принимается
решение.

**Греп на обе эры — `feed-deck ` с пробелом:** ловит и `feed-deck shadow:`, и `feed-deck build:`,
а аварийные строки модуля пишутся как `feed-deck:` вплотную и в выборку не попадают (ради этого
переименован один warning в `items.py`).

**Объём в бою — ~50–70 строк в сутки.** В боевом режиме сборка идёт не по промаху кэша: при
`cursor is None` `serve_page` пересобирает колоду безусловно (`feed_deck_min_rebuild_sec` по
умолчанию 0, троттлинг выключен), то есть на каждое открытие ленты. Предпосылка та же, что у
shadow, поэтому 205 строк за четыре дня переносятся один в один плюс редкая ступень протухшего
ключа. Семплирование не нужно.

**Тесты:** 2 в [test_feed_deck.py](../backend/tests/test_feed_deck.py) — бой пишет ровно одну
строку без `overlap@20`, shadow пишет ровно одну и не задваивает.

**Гейты:** нет (наблюдаемость, алгоритм и флаги не тронуты). **Прод:** бэкенд, **до флипа**.

## B-102 ✅ 🐞 — упавшая картинка была неотличима от отсутствующей и никуда не сообщалась (2026-09-07)

**Наблюдение:** обращение #3 (06.09, Казань, первый день в приложении): «почему я не вижу фото
вещей? из всей ленты отображается с фото только несколько вещей». Разбор упёрся в стену. На
сервере всё чисто: 102 живые вещи, 241 кадр, все отдают 200 через `uploads.swapswap.ru`, у каждого
кадра есть blurhash, в её сессии ни одного не-200 и ни одной 5xx за четверо суток. Дошли ли до
телефона сами JPEG'и — ответить было НЕЧЕМ.

**Диагноз.** У [Img.tsx](../mobile/src/components/ui/Img.tsx) не было `onError`. Из этого следовали
сразу три вещи. Во-первых, повтора не было: expo-image сама не переспрашивает, и один потерянный
пакет оставлял кадр ненарисованным навсегда. Во-вторых, из-за blurhash недокачанный кадр выглядит
ровно как отсутствующий — размытое пятно, — поэтому человек описывает это как «вещи без фото», а
мы ищем не там. В-третьих, канал `/client-logs` за четыре дня принял **ноль** строк: не потому,
что всё хорошо, а потому, что сообщать было некому.

Усугубляет [SwipeDeck.tsx](../mobile/src/components/feed/SwipeDeck.tsx): на каждый свайп в очередь
уходит до ~13 адресов (все кадры текущей и следующей карточки плюс по первому у трёх следующих),
отмены для пролистанных нет, медиана кадра 200 КБ. На слабом канале очередь не рассасывается — чем
быстрее листаешь, тем меньше кадров успевает прийти.

**Правка.** Один повтор через 1.2 с (половина случаев чинится сама, человек просто видит фото) и
два счётчика в [mediaErrors.ts](../mobile/src/lib/mediaErrors.ts): `media_retry` — кадр взялся со
второго раза (канал плохой, фото человек увидел), `media_fail` — не взялся и после повтора (не
увидел). Третьей попытки нет намеренно: на битом адресе она крутилась бы вечно.

Состояние повтора хранит АДРЕС, а не номер попытки: вьюхи в ленте переиспользуются, и «сбросить
счётчик при смене uri» пришлось бы делать эффектом с `setState` (его же запрещает
`react-hooks/set-state-in-effect`). Выведение попытки из пропа чинит смену адреса само, а таймер,
доживший от прошлой карточки, запишет чужой адрес и просто ни на что не сойдётся.

**Лог — пример, счётчик — масштаб.** В `/client-logs` уезжает не больше пяти строк за эпизод: у
ручки антифлуд 30 POST/час на аккаунт, а на мёртвом канале падает каждый кадр — без дросселя мы
забили бы себе лог и потеряли настоящие краши. Сколько их было на самом деле, говорит `media_fail`
в `client:session_end`. Это и есть главное: поток анонимный, поэтому считается по ВСЕМ, и следующий
такой вопрос закрывается числом «один человек или каждый третий», а не разбором одного обращения.

**Мина в именах ключей.** Ключ `photo_errors`, который просился по смыслу, уронил бы не себя, а всё
событие `client:session_end` целиком: серверный анти-ПД-гард
([analytics.py](../backend/app/services/analytics.py), `_FORBIDDEN_PROP_SUBSTRINGS`) режет ключи с
«photo»/«image»/«url», а роутер на такой ключ дропает событие (`ValueError` → `continue`). Пропал
бы единственный источник KPI, и заметили бы это по пустым графикам. Отсюда имена `media_*` и
регресс-замок в тестах — копия серверного списка дословно, потому что общих типов у проектов нет.

Строка лога несёт хост и бакет, но не имя файла и не подпись: через `Img` идут и presigned-ссылки
приватного бакета, а строки выдаются наружу ручкой `GET /admin/logs/dump` (дисциплина D-60).

**Тесты:** 11 в [mediaErrors.test.ts](../mobile/src/lib/__tests__/mediaErrors.test.ts) — раздельный
учёт повтора и провала, сброс на границе эпизода, дроссель (5 строк при 40 падениях, счётчик растёт
дальше), обрезка имени файла и подписи, и замок на имена ключей props.

**Гейты:** нет (багфикс + наблюдаемость, поведение продукта не меняется). **Прод:** мобилка, OTA
опубликован 2026-09-07 с коммита `eec6a4a` (префлайт полный + `--ota` зелёные) в обе линии
runtimeVersion: 0.1.1 — группа `66d2b6e3`, 0.1.0 — группа `cf7346d2`.

## B-103 ✅ 🐞 — обращения приходили без версии сборки (2026-09-07)

**Наблюдение:** в CRM у обращения #3 стоит «версия —». И у всех остальных тоже: поле пустое всегда.

**Диагноз.** `app_version` есть и в схеме бэка (`schemas/feedback.py`, `max_length=40`), и в
`submitFeedback`, а [FeedbackComposeScreen.tsx](../mobile/src/screens/feedback/FeedbackComposeScreen.tsx)
его просто не передавал. Комментарий рядом объяснял, почему так: «не тянем expo-constants ради
одного поля на альфе, одна сборка в обороте». Оба довода умерли. Зависимости не нужно —
`readAppVersion` уже живёт в `lib/clientLog` на expo-updates, который и так в бандле. Сборок в
обороте больше одной с выпуска 0.1.1: линии 0.1.0 и 0.1.1 живут одновременно, OTA публикуется на
обе. Цена выяснилась на первом же разборе: «баг текущего бандла» неотличим от «человек на старой
сборке», а это разные решения — чинить и катить OTA или ждать обновления из стора.

**Правка.** Одна строка: `appVersion: readAppVersion()`. Формат тот же, что у логов —
`<runtimeVersion>+<8 символов updateId>`, ≤40 символов, ровно кап поля у бэка (тест на длину уже
стоит в `clientLog.test.ts`), поэтому 422 на обращении не будет. Админка формат уже показывает.

**Гейты:** нет (диагностическое поле, ПД не добавляется). **Прод:** мобилка, тем же OTA, что
B-102 (группы `66d2b6e3` / `cf7346d2`).
