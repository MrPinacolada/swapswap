# Сторонние компоненты, встроенные в приложение

Реестр ассетов и библиотек с обязательной атрибуцией. По одной записи на файл/пакет; текст
лицензии лежит рядом с ассетом сайдкаром. Экран «Открытые лицензии» внутри приложения пока не
построен (TECHDEBT), этот файл его заменяет для ревью.

| Компонент | Версия | Лицензия | Копирайт | Где | Текст лицензии |
| --- | --- | --- | --- | --- | --- |
| Phosphor Icons (иконочный шрифт, Regular, сабсет 71 глиф) | @phosphor-icons/web 2.1.2 | MIT | Copyright (c) 2020-2021 Phosphor Icons | `src/assets/Phosphor.ttf`, `src/lib/phosphor.ts` | `src/assets/Phosphor.LICENSE.txt` |
| expo-blur (нативное размытие: таб-бар, пилюля «Примерить», T-17) | expo-blur 56.0.4 | MIT | Copyright (c) 2015-present 650 Industries, Inc. (aka Expo) | нативный модуль, сборка 0.1.2+; `src/lib/nativeBlur.ts` | `licenses/expo-blur.LICENSE.txt` |
| BlurView (Android-реализация размытия, транзитивно из expo-blur) | com.github.Dimezis:BlurView version-3.1.0 | Apache-2.0 | Copyright 2025 Dmytro Saviuk | AAR линкуется в APK (`expo-blur/android/build.gradle`), с JitPack при сборке | `licenses/BlurView.Apache-2.0.txt` |

Уже отгружаемые и пока не внесённые сюда: Ionicons и MaterialCommunityIcons через
`@expo/vector-icons` (MIT / Apache 2.0), Golos Text и Unbounded через `@expo-google-fonts/*`
(OFL 1.1: копия лицензии обязательна, шрифт нельзя продавать отдельно). Гейт expo-blur
(2026-09-17) назвал это долгом прежнего гейта, не блокером; внести одной партией.
