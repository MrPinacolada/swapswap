/**
 * Согласие на доставку пушей через зарубежные сервисы: отправка с ПОВТОРОМ (D-129 §5.4).
 *
 * ЗАЧЕМ ОТДЕЛЬНЫЙ МОДУЛЬ, А НЕ ВЫЗОВ ИЗ ПРАЙМЕРА. Праймер спрашивал согласие один раз и глотал
 * ошибку сети: `try { await grantPushConsent() } catch {}`. Дальше исход помечался как `granted`,
 * а он ТЕРМИНАЛЬНЫЙ — праймер не возвращается никогда. Получалась комбинация, которую человек не
 * может починить сам и даже не может заметить: разрешение ОС выдано, токен на сервере живой, в
 * системных настройках всё зелёное, а `push_transborder_consent` навсегда `false` — то есть
 * каждый пуш умирает на серверном гарде `push_send:no_consent`. Экрана «Уведомления» в релизе 1
 * нет, второй попытки взять согласие не было ниоткуда.
 *
 * Отсюда очередь из одного элемента: неудачная отправка запоминается на устройстве и
 * досылается при следующей регистрации токена (`registerForPush` зовётся на каждом холодном
 * старте и на каждом входе). Хранилище обычное, не SecureStore: секрета здесь нет — только
 * пометка «мы должны серверу одно согласие» и платформа для строки аудита.
 *
 * ⚠️ Это НЕ «согласие по умолчанию». Пометка ставится только после того, как человек включил
 * галку и нажал «Разрешить»: она про недоставленный запрос, а не про предполагаемое согласие.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';

import { grantPushConsent } from '../api/push';

const PENDING_KEY = 'push:consent_pending';

async function readPending(): Promise<string | null> {
  try {
    return await AsyncStorage.getItem(PENDING_KEY);
  } catch {
    return null;
  }
}

async function writePending(platform: string | null): Promise<void> {
  try {
    if (platform) await AsyncStorage.setItem(PENDING_KEY, platform);
    else await AsyncStorage.removeItem(PENDING_KEY);
  } catch {
    // хранилище недоступно — переживём: хуже, чем было, не станет
  }
}

/**
 * Отправить согласие. `true` — сервер принял; `false` — не дошло и поставлено в очередь.
 * Не бросает: человек не должен разбираться с нашей сетью в момент, когда он согласился.
 */
export async function submitPushConsent(platform: string): Promise<boolean> {
  try {
    await grantPushConsent(platform);
    await writePending(null);
    return true;
  } catch {
    await writePending(platform);
    return false;
  }
}

/** Есть ли неотправленное согласие (для тестов и диагностики). */
export async function hasPendingPushConsent(): Promise<boolean> {
  return (await readPending()) !== null;
}

/**
 * Дослать согласие, если прошлая попытка не дошла. Зовётся из `registerForPush` — то есть на
 * каждом холодном старте и при каждом входе, пока не получится.
 */
export async function flushPendingPushConsent(): Promise<void> {
  const platform = await readPending();
  if (!platform) return;
  try {
    await grantPushConsent(platform);
    await writePending(null);
  } catch {
    // не вышло и в этот раз — пометка остаётся, попробуем на следующем старте
  }
}
