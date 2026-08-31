import * as Updates from 'expo-updates';
import { Linking, Platform } from 'react-native';

import { api } from '../api/client';
import { isNewer } from './version';

/**
 * «Вышла новая версия приложения» — обе платформы, ведём В МАГАЗИН (owner 2026-08-31).
 *
 * Что изменилось и почему. Плашка родилась (2026-07-30) ради APK с лендинга: магазин про такие
 * установки не знал, а OTA целится в конкретный runtimeVersion, поэтому в момент выпуска 0.1.1
 * все установки 0.1.0 оказывались отрезаны от обновлений навсегда и молча — сказать им было
 * некому. Выяснилось, что ключ подписи APK и ключ подписи в Google Play — ОДИН И ТОТ ЖЕ: Play
 * опознаёт установку с лендинга как свою. APK с лендинга снят, остались только магазины.
 *
 * Плашка при этом никуда не делась и получила вторую платформу: автообновление у людей бывает
 * выключено или ограничено Wi-Fi, а на iOS обновление вообще ждёт, пока человек сам откроет
 * App Store. Разница только в том, куда ведёт кнопка: теперь в магазин, а не на файл.
 *
 * Отсюда же ушли оба прежних гейта — `Platform.OS !== 'android'` и `isDirectDistribution`
 * (только APK-канал). Второй существовал против политики Play «Device and Network Abuse»
 * (приложение не обновляет себя мимо магазина); отправка человека В магазин под неё не
 * подпадает — это ровно тот механизм обновления, которого политика и требует.
 *
 * Почему без новых зависимостей: плашка обязана долететь до тех, кто УЖЕ установил приложение,
 * то есть по OTA. Любой новый нативный модуль (expo-application, expo-constants) требовал бы
 * ровно той сборки, о которой мы пытаемся сообщить. `Updates.runtimeVersion` уже в бандле и при
 * политике `appVersion` равен версии установленной сборки — на обеих платформах.
 */

export type UpdatePlatform = 'android' | 'ios';

export interface AppUpdate {
  latest: string;
  url: string;
}

/**
 * Куда вести, если бэк прислал пустую ссылку. Адреса карточек постоянны (привязаны к
 * `ru.swap.app` / ASC app id `6793574252`), поэтому дублирование с бэком безопасно, а
 * альтернатива — кнопка «Обновить», которая никуда не ведёт.
 */
export const STORE_URL: Record<UpdatePlatform, string> = {
  android: 'https://play.google.com/store/apps/details?id=ru.swap.app',
  ios: 'https://apps.apple.com/app/id6793574252',
};

/**
 * Прямой интент в приложение Google Play (минуя браузер и выбор «чем открыть»). Пробуется
 * первым; если Play нет или он отключён — `openURL` отклоняется, и мы уходим на веб-карточку.
 */
const ANDROID_MARKET_URL = 'market://details?id=ru.swap.app';

/** `Platform.OS` шире наших двух значений (web/macos/windows) — там обновлять нечего. */
function currentPlatform(): UpdatePlatform | null {
  if (Platform.OS === 'android') return 'android';
  if (Platform.OS === 'ios') return 'ios';
  return null;
}

/**
 * Чистое решение «показывать плашку или нет» — вынесено из сетевой обвязки, чтобы его можно
 * было запереть тестами: ошибка стоит либо «человек не узнал про обновление», либо «плашка
 * врёт на свежей сборке», и второе убивает доверие ко всем следующим.
 *
 * null — обновляться незачем или мы не уверены. Молчим при любом сомнении.
 */
export function decideUpdate(
  current: string | null | undefined,
  platform: UpdatePlatform,
  remote: { latest?: string | null; url?: string | null } | null | undefined,
): AppUpdate | null {
  if (!current) return null; // дев-режим/Expo Go — версии нет, сравнивать не с чем
  const latest = remote?.latest;
  if (!latest) return null; // пустая версия = kill-switch на бэке
  if (!isNewer(latest, current)) return null;
  // Пустой url бэка плашку НЕ гасит: выключатель ровно один (версия), а вести в магазин мы
  // умеем и сами.
  return { latest, url: remote?.url || STORE_URL[platform] };
}

/** Спрашивает бэк про последнюю нативную сборку СВОЕЙ платформы. */
export async function checkAppUpdate(): Promise<AppUpdate | null> {
  const platform = currentPlatform();
  if (!platform) return null;
  const current = Updates.runtimeVersion;
  if (!current) return null;
  try {
    const out = await api<AppUpdate>(`/app/version?platform=${platform}`);
    return decideUpdate(current, platform, out);
  } catch {
    return null; // сеть/404/500 — не наша забота, плашка просто не покажется
  }
}

/**
 * Открывает карточку приложения в магазине. На Android сперва пробуем `market://` (открывается
 * само приложение Play, без промежуточного браузера), а веб-ссылка с бэка остаётся фолбэком —
 * на устройствах без Play (или с отключённым) интент отваливается.
 */
export async function openStore(url: string): Promise<void> {
  if (Platform.OS === 'android') {
    try {
      await Linking.openURL(ANDROID_MARKET_URL);
      return;
    } catch {
      // Play не установлен/отключён — уходим на веб-карточку ниже.
    }
  }
  try {
    await Linking.openURL(url);
  } catch {
    // Открыть нечем. Молча: плашка не повод для алерта, а человек всё равно ничего не решит.
  }
}
