# Сборка 0.1.2 (D-148): что внутри, порядок, проверки

> **Сверено с кодом 2026-09-29.** Историческая инструкция, выполнена: 0.1.2 собрана 2026-09-17
> (`build/swap-0.1.2.{aab,apk,ipa}`). Часть про подпись OTA не сработала: подпись требует EAS
> Enterprise, которого нет, и линия 0.1.2 OTA не получает. Её заменили сборка 0.1.3 без подписи
> (на ревью с 2026-09-24) и 0.1.4 (подготовлена 2026-09-29). Текущий порядок — только
> [releasing.md](./releasing.md).
>
> Общая механика OTA/сборок — [releasing.md](./releasing.md). Play — [google-play-release.md](./google-play-release.md).
> Повод — разбор логов 03–17.09: [../research/logs-review-2026-09-17/README.md](../research/logs-review-2026-09-17/README.md).

## Что сейчас иначе (сверка 2026-09-29)

Текст ниже не переписан, это чеклист 17.09. Что с ним стало (источник, если не указано иное, —
releasing.md, «Операционные правила именно для SWAP»):

1. **Подпись OTA (п. 3 таблицы) не работает.** С 2026-09-24 известно: `eas update
   --private-key-path` требует тарифа EAS Enterprise, у аккаунта его нет. Сборка 0.1.2 с вшитым
   сертификатом неподписанное обновление не применит, поэтому **линия 0.1.2 не получает OTA
   вообще** и в цикле публикации пропускается. Из этого документа устарели: шаг 5 «После
   выкладки», строка «Подписанное OTA» в проверках, раздел «Откат» и фраза «Обновления
   подписаны» в тексте для сторов.
2. **0.1.2 до Play не дошла** (на 24.09 в Play не отправлена, только TestFlight). Людей с 0.1.2
   выводит плашка «Вышла новая версия» через магазин после выхода следующей сборки
   (`APP_UPDATE_ANDROID_VERSION` / `APP_UPDATE_IOS_VERSION`).
3. **0.1.3** собрана БЕЗ блока подписи: Android versionCode 8, iOS build 30, на ревью с
   2026-09-24. Публикации OTA идут без `--private-key-path` на линии 0.1.4, 0.1.3, 0.1.1, 0.1.0.
4. **0.1.4** подготовлена 2026-09-29 ради нативной AppMetrica (D-165): Android versionCode 9,
   iOS build 31 в TestFlight. `mobile/app.json` сейчас на `version` 0.1.4, в `updates` нет ни
   `codeSigningCertificate`, ни `codeSigningMetadata`. Пояснение `extra._otaNotes.codeSigning` в
   `app.json` по-прежнему говорит «подпись ВКЛЮЧЕНА» — это устаревший комментарий, не настройка.
5. **Что осталось в силе из таблицы:** `fallbackToCacheTimeout: 3000`, фон сплэша `#f4ebef`,
   `expo-blur` ~56.0.4 (`mobile/package.json`), `.easignore` в корне (в git).
6. **Лендинг (шаг 4 «После выкладки»)** в репозитории не сделан: `frontend-landing/public/swap.apk`
   последний раз менялся 2026-07-29, то есть это по-прежнему 0.1.0.
7. Команды сборки ниже используют `swap-0.1.2.*` в именах файлов; для новых сборок брать блок
   «Команды» из releasing.md с текущей версией.

## Что едет в сборку (нативная поверхность, по OTA не доедет)

| # | Изменение | Файлы | Зачем |
| --- | --- | --- | --- |
| 1 | `version` 0.1.1 → 0.1.2 | `mobile/app.json` | новая линия runtimeVersion со свежим встроенным JS |
| 2 | `fallbackToCacheTimeout` 0 → 3000 | `mobile/app.json` | первая сессия новой установки дожидается OTA |
| 3 | подпись OTA: `codeSigningCertificate` + `codeSigningMetadata` | `mobile/app.json`, `mobile/certs/certificate.pem`, ключ в `mobile/credentials/ota-signing/` | D-16, решение владельца от 2026-07-30 |
| 4 | `expo-blur` 56.0.4 | `mobile/package.json`, `package-lock.json`, `src/lib/nativeBlur.ts`, `THIRD_PARTY_NOTICES.md`, `licenses/` | T-17, гейт лицензии пройден |
| 5 | фон сплэша `#F7E0DE` → `#f4ebef` | `mobile/app.json`, `src/theme.ts`, `OtaReloadHost.tsx` | сплэш в палитре, второй шов оверлея |
| 6 | `.easignore` = `.gitignore` + ключ подписи | корень репо | иначе ключ уехал бы в архив EAS |

Что осталось как было и почему — в D-148 («Что НЕ вошло»).

## До сборки (владелец)

1. `./scripts/preflight.sh` полный (бэк не менялся, но мобилка и бандл — да). Отдельно глазами:
   `npx tsc --noEmit` в `mobile/`, тесты `otaReload`, `nativeBlur`, `nativeCamera`,
   `pushNativeMissing`.
2. `git status`: в архив EAS уезжает **рабочее дерево** по `.easignore`, не коммит. Мусорных
   файлов в `mobile/` быть не должно; `mobile/.env` убрать (`mv .env /tmp/env_backup`, вернуть
   `trap`'ом), `EXPO_PUBLIC_DEV_TOKEN` не экспортирован.
3. На месте: `mobile/google-services.json`, `mobile/credentials.json` + `credentials/swap-local.keystore`,
   `mobile/certs/certificate.pem`, `mobile/credentials/ota-signing/private-key.pem`,
   `~/Desktop/AuthKey_N9PNB4Y2DD.p8`. **Бэкап `private-key.pem` туда же, куда `swap-signing-key.zip`, до сборки.**
4. `eas build:version:get -p android` — запомнить versionCode; Play поднимет его, APK подхватит.
5. Gradle качает `com.github.Dimezis:BlurView` с **jitpack.io**. Если из РФ не резолвится, сборка
   упадёт на зависимостях (не в рантайме): греть кэш через тот же маршрут, что для остальных
   зарубежных ресурсов.
6. `JAVA_HOME=$(/usr/libexec/java_home -v 17)`; при залповых отказах Gradle — `pkill -f GradleDaemon; pkill -f KotlinCompileDaemon`.

## Порядок сборки

```bash
cd mobile && mv .env /tmp/env_backup && trap 'mv /tmp/env_backup .env' EXIT
unset EXPO_PUBLIC_DEV_TOKEN EXPO_PUBLIC_DEV_SPLASH_MS
export JAVA_HOME=$(/usr/libexec/java_home -v 17)

# 1. Play (AAB, канал play, autoIncrement)
CI=1 eas build -p android --profile production --local --output ../build/swap-0.1.2.aab
# 2. APK для лендинга (канал production, номер уже поднят Play-сборкой)
CI=1 eas build -p android --profile local --local --output ../build/swap-0.1.2.apk
# 3. iOS в облаке
export EXPO_ASC_API_KEY_PATH="$HOME/Desktop/AuthKey_N9PNB4Y2DD.p8" EXPO_ASC_KEY_ID="N9PNB4Y2DD" \
       EXPO_ASC_ISSUER_ID="84104061-874c-443c-87e2-a004aa9ffe47"
eas build -p ios --profile production-ios --non-interactive --clear-cache
eas submit -p ios --profile production --latest --non-interactive
```

## Проверка артефактов до отправки

- APK: версия и модули внутри
  ```bash
  unzip -p ../build/swap-0.1.2.apk AndroidManifest.xml | strings | grep -E '^0\.1\.[0-9]$'   # 0.1.2
  for d in $(unzip -l ../build/swap-0.1.2.apk | awk '/classes[0-9]*\.dex/{print $4}'); do
    unzip -p ../build/swap-0.1.2.apk "$d" | strings | grep -c 'expo/modules/blur'; done        # > 0 хотя бы в одном
  unzip -l ../build/swap-0.1.2.apk | grep -i 'certificate.pem\|expo-updates'                 # сертификат в ассетах
  ```
  Подпись: `apksigner verify --print-certs` → SHA-256 `C1:DB:26:93…` (тот же keystore, иначе
  обновления поверх розданных APK не встанут).
- IPA: `otool -L Payload/SWAP.app/SWAP` — каждый `@rpath/*.framework` есть в `Frameworks/`
  (прецедент DYLD-краша 2026-07-23), `ExpoBlur` среди фреймворков.
- Оба: `Updates.runtimeVersion` = `0.1.2` (видно в `client-logs` как `v=0.1.2`), каналы `play` /
  `production` (Android APK и iOS).

## После выкладки

1. iOS: TestFlight → App Store review. В ASC «Sign-In Information» — демо-номер `+79990077777` /
   `746310`; `DEMO_LOGIN_PHONE` / `DEMO_LOGIN_CODE` в проде должны стоять (иначе 2.1).
2. Play: трек production, staged rollout по вкусу; `Managed publishing` off → публикует аппрув.
3. Когда сборки доступны в сторах: в Coolify `APP_UPDATE_ANDROID_VERSION=0.1.2`,
   `APP_UPDATE_IOS_VERSION=0.1.2` → плашка «Вышла новая версия» у линий 0.1.1/0.1.0 ведёт в магазин.
4. Лендинг: заменить `frontend-landing/public/swap.apk` (сейчас **0.1.0 от 29.07**) и
   `VITE_APK_VERSION` / `VITE_APK_BUILD_DATE` / `VITE_APK_SHA256` (`shasum -a 256`).
5. Первая OTA после сборки — по процедуре трёх линий с `--private-key-path` (releasing.md).
   `eas update:list --branch production` должен показывать Code Signing Key, а не `N/A`.

## Проверки на живом устройстве (первая сборка 0.1.2)

| Что | Как | Ожидание |
| --- | --- | --- |
| Первый запуск ждёт OTA | установить, опубликовать любое OTA, холодный старт | сплэш ≤ 3 с, `client-logs` `v=0.1.2+<updateId>` уже в первой сессии |
| Праймер уведомлений | чистая установка, iOS и Android 13+, опубликовать первую вещь | шторка выходит, «Разрешить» поднимает системный диалог, `client:push_permission granted=true trigger=first_item`, `client:push_registered` |
| Тап по пушу на iOS | получить `deal:message`, тапнуть в шторке | `client:push_opened platform=ios` (за 03–17.09 с iOS их 0 при 62 отправках) |
| FID до согласия | снифер (Charles/mitmproxy) на Android до праймера | нет трафика на `firebaseinstallations.googleapis.com` (гард `withPushNativeGuards`, честная граница описана в плагине) |
| Сплэш | холодный старт, потом возвращение из фона с ожидающим OTA | нативный сплэш, оверлей и JS-сплэш одного цвета `#f4ebef`; на телефоне с 0.1.1 оверлей по-прежнему `#F7E0DE` |
| Подписанное OTA | опубликовать с ключом, дождаться применения на 0.1.2 и на 0.1.1 | обе применили; без ключа 0.1.2 должно НЕ применить (`ota reload failed` в client-logs) |
| Блюр | после того, как `BlurView` встанет под бар по OTA | стекло на 0.1.2, заливка на 0.1.1 |

## Что нового (черновик для сторов, ≤ 500 знаков Play)

> Уведомления о заявках и ответах теперь доходят с первого запуска. Приложение подхватывает
> обновления сразу после установки, а не со второго раза. Обновления подписаны: телефон применяет
> только то, что выпустили мы. Мелкие исправления.

Проверить перед вставкой: нет «сосед», «рядом», «в твоём районе», «матч», нет длинного тире.

## Известное и принятое в этой сборке

- `expo doctor` внутри `eas build` даёт 2 ✖, сборка их не блокирует:
  - **Hermes V1 memory regression** (Hermes 250829098.0.10 из RN 0.85.3, растёт память у
    приложений с reanimated/worklets). Фикс только в Expo SDK 57 / RN 0.86.2, на SDK 56 фикса
    нет. У живой 0.1.1 то же самое. Если на 0.1.2 поедут OOM-краши на слабых Android, ответ —
    переезд на SDK 57 отдельной задачей, а не патч этой сборки.
  - Версии пакетов: `jest`/`@types/jest` 30 против ожидаемых 29 (только дев), патч-отставания
    expo/expo-updates/expo-image и др. (решение D-148: не бампать под сборку из-за Swift-6
    патчей на ядро).

## Откат

Сборку из стора не отозвать; правки JS для линии 0.1.2 едут OTA как обычно (с ключом). Если ключ
подписи потерян до первой OTA — пересобрать 0.1.3 с новым сертификатом, линию 0.1.2 обновить
нельзя. Линии 0.1.1/0.1.0 продолжают получать OTA по своей процедуре независимо от 0.1.2.
