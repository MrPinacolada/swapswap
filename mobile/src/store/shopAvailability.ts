import { AppState } from 'react-native';
import { create } from 'zustand';

import { isShopFeedOffError, SHOP_FEED } from '../lib/shopFeed';

/**
 * REL (план ленты 25.09): жив ли Shop на СЕРВЕРЕ. Клиентский флаг `SHOP_FEED` и серверный
 * `SHOP_FEED_ENABLED` едут независимо (OTA и деплой), и OTA с поднятым `SHOP_FEED_RELEASE` на
 * бэке с выключенным флагом ставила человека на позицию `main`, а Kids вела в `ShopFeedScreen`,
 * где 404 и «Повторить» навсегда. Мама в Kids теряла ленту целиком.
 *
 * Правило: пока сервер не сказал «ленты нет», считаем, что она есть (флаг клиента поднимают
 * вместе с серверным). Услышали 404 `not_found` от `/shop/*` — приложение живёт как без Shop:
 * развилка лент ведёт в Даром (позиция `kids` = прежний детский режим Даром), шапка, шторка
 * выбора ленты и бар — как до эпика. Позицию на диске и на сервере НЕ трогаем: включат флаг —
 * человек вернётся туда, где был.
 *
 * Обратно: на каждом выходе на передний план, пока Shop «выключен», зовётся пробник. Сам пробник
 * ставит экран Shop (`installShopProbe`), чтобы этот стор не тянул `api/shop` — ветка Shop при
 * выключенном `SHOP_FEED` в рантайме не грузится вовсе (замок `shopFeedLock.test`).
 */
interface ShopAvailabilityState {
  serverOff: boolean;
}

export const useShopAvailability = create<ShopAvailabilityState>(() => ({ serverOff: false }));

let probe: (() => Promise<unknown>) | null = null;
let probing = false;

export function installShopProbe(fn: (() => Promise<unknown>) | null): void {
  probe = fn;
}

/** Исход запроса к `/shop/*`: `null` — ответ пришёл, иначе ошибка. Только 404 `not_found`
 * выключает Shop; сбой сети оставляет всё как было. */
export function reportShopResponse(error: unknown | null): void {
  const off = useShopAvailability.getState().serverOff;
  if (error == null) {
    if (off) useShopAvailability.setState({ serverOff: false });
    return;
  }
  if (!off && isShopFeedOffError(error)) useShopAvailability.setState({ serverOff: true });
}

/** Спросить сервер ещё раз (выход на передний план). */
export async function reprobeShop(): Promise<void> {
  if (!SHOP_FEED || probing || probe == null || !useShopAvailability.getState().serverOff) return;
  probing = true;
  try {
    await probe();
    reportShopResponse(null);
  } catch (e) {
    reportShopResponse(e);
  } finally {
    probing = false;
  }
}

/** Лента Shop доступна: клиентский флаг поднят и сервер её не выключил. */
export function useShopLive(): boolean {
  const serverOff = useShopAvailability((s) => s.serverOff);
  return SHOP_FEED && !serverOff;
}

if (SHOP_FEED) {
  AppState.addEventListener('change', (s) => {
    if (s === 'active') void reprobeShop();
  });
}
