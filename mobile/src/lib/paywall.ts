import type { NativeStackNavigationProp } from '@react-navigation/native-stack';

import type { RootStackParamList } from '../navigation/types';
import { useAccess } from '../store/access';
import { useToast } from '../store/toast';
import type { AccessParams } from './access';
import { openAccess } from './accessOpen';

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
