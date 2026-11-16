import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../navigation/types';
import { useAccess } from '../store/access';
import { useLimitSheet } from '../store/limitSheet';
import { useToast } from '../store/toast';
import type { AccessParams } from './access';
import { openAccess } from './accessOpen';
import { type LimitContext, type LimitPart, limitCopy } from './limitSheet';
import { fetchOpenNowFrom } from './payments';

/** Сколько после ухода на оплату не зовём платить снова: столько же экран оплаты ждёт ответ кассы.
 *  Дольше нельзя: отказалась на странице кассы, и экран должен открыться снова. */
const PAYMENT_QUIET_MS = 120_000;

/**
 * Сквозной paywall (D-189): действие без остатка ведёт на экран доступа, без тостов и серых кнопок.
 * `false` — вести некуда (касса выключена, демо-логин сторов), и вызывающий решает сам.
 */
export async function openPaywall(
  nav: NativeStackNavigationProp<RootStackParamList>,
  params: AccessParams,
): Promise<boolean> {
  const st = useAccess.getState();
  const features = st.features ?? (await st.refresh());
  if (!features?.access_on) return false;
  if (st.awaitingSince != null && Date.now() - st.awaitingSince < PAYMENT_QUIET_MS) {
    useToast.getState().show('Платёж обрабатывается. Покажу, как только дойдёт.');
    return true;
  }
  void openAccess(nav, params);
  return true;
}

/**
 * Мягкий экран исчерпания (SPEC-2, шаг 6; D-192 вместо D-189 для примерки и образа на фото):
 * шторка «когда будет снова» с выходом «Открыть сейчас». Дата берётся из свежих `Features`; даты
 * нет (у платных примерки внутри срока, сбой запроса) — прежний экран доступа. `false` — вести
 * некуда, вызывающий решает сам (как у `openPaywall`).
 */
export async function openLimit(
  nav: NativeStackNavigationProp<RootStackParamList>,
  part: LimitPart,
  ctx: LimitContext = {},
): Promise<boolean> {
  // Свежие числа: до отказа сервера экран мог жить с прошлым остатком и без даты возврата.
  const features = (await useAccess.getState().refresh()) ?? useAccess.getState().features;
  const copy = limitCopy(part, features, ctx);
  if (!copy) return openPaywall(nav, { trigger: 'tryon_out' });
  const priceFrom = copy.canOpen ? await fetchOpenNowFrom(part).catch(() => null) : null;
  useLimitSheet.getState().show({
    ...copy,
    priceFrom,
    openNow: () => void openPaywall(nav, { trigger: 'tryon_out' }),
    onTakeItem: () => nav.navigate('Tabs', { screen: 'Wardrobe', params: { addSeq: Date.now() } }),
  });
  return true;
}
