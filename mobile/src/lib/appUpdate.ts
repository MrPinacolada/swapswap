import * as Updates from 'expo-updates';
import { Platform } from 'react-native';

import { api } from '../api/client';
import { isDirectDistribution } from './distribution';
import { isNewer } from './version';

/**
 * «Вышла новая версия приложения» для Android (owner 2026-07-30).
 *
 * Зачем: APK раздаётся мимо магазинов. JS прилетает по OTA сам, но НАТИВНАЯ сборка — нет:
 * обновление целится в конкретный runtimeVersion, и в момент выпуска 0.1.1 все установки 0.1.0
 * оказываются отрезаны от обновлений навсегда и молча. Магазин бы сказал «доступно обновление» —
 * у нас этого некому сделать.
 *
 * Только для APK с лендинга (канал обновлений `production`). В сборке для Google Play баннер
 * молчит: там обновления раздаёт магазин, а самообновление мимо него запрещено политикой
 * Device and Network Abuse (см. lib/distribution.ts).
 *
 * Почему без новых зависимостей: баннер обязан долететь ДО ТЕХ, КТО УЖЕ УСТАНОВИЛ приложение,
 * то есть по OTA. Любой новый нативный модуль (expo-application, expo-constants) требовал бы
 * ровно той сборки, о которой мы пытаемся сообщить. `Updates.runtimeVersion` уже в бандле и при
 * политике `appVersion` равен версии установленной сборки — этого достаточно.
 */

export interface AndroidVersion {
  latest: string;
  url: string;
}

/**
 * null — обновляться незачем (или мы не уверены). Молчим при любом сомнении: ложный баннер
 * «обновись» на свежей сборке разрушает доверие ко всем следующим.
 */
export async function checkAndroidUpdate(): Promise<AndroidVersion | null> {
  if (Platform.OS !== 'android') return null; // iOS обновляется через TestFlight/App Store
  // Только лендинг-APK: в Play-сборке скачивание APK из приложения — нарушение Device and
  // Network Abuse (самообновление мимо магазина). Platform.OS каналы не различает.
  if (!isDirectDistribution) return null;
  const current = Updates.runtimeVersion;
  if (!current) return null; // дев-режим/Expo Go — версии нет, сравнивать не с чем
  try {
    const out = await api<AndroidVersion>('/app/android-version');
    if (!out.latest || !out.url) return null; // kill-switch на бэке
    return isNewer(out.latest, current) ? out : null;
  } catch {
    return null; // сеть/500 — не наша забота, баннер просто не покажется
  }
}
