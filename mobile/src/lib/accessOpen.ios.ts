import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { AppState, Linking, Platform } from 'react-native';

import { grantTelegramConsent } from '../api/telegram';
import type { RootStackParamList } from '../navigation/types';
import { accessStamp, useAccess } from '../store/access';
import { useProfile } from '../store/profile';
import { useToast } from '../store/toast';
import { accessLine, ceilingLine, statusLine, type AccessParams } from './access';
import { haptics } from './haptics';
import { botOffer } from './payments';
import { track } from './telemetry';

/**
 * iOS: доступ на 30 дней — сразу в Telegram, без промежуточного экрана (владелец 23.10: «зачем она
 * вообще нужна?»). Тарифы и оплату присылает бот (решение 1 от 23.10, Apple 3.1.1); в приложении
 * ни цен, ни тарифов, ни слов про оплату.
 *
 * Нет согласия на Telegram — шторки нет (владелец 23.10: «не надо шторку — сразу в бота»): нажатие
 * записывает согласие само, потом снова `bot-offer`. Без записанного согласия бот не пришлёт
 * тарифы после привязки. Риск «согласие без пояснения о передаче за рубеж» — за владельцем
 * (`24-wave6-spec.md`, правки по симулятору). Бот не привязан —
 * ссылка привязки (тарифы придут сразу после «подключён»). Привязан — сообщение уже ушло, открываем
 * чат. Вернулась в приложение, а доступ сменился — тост «Basic включён до …» (если сокет не успел).
 */
export async function openAccess(
  _nav: NativeStackNavigationProp<RootStackParamList>,
  params: AccessParams,
): Promise<void> {
  const toast = useToast.getState();
  haptics.commit();
  track('client:bot_offer_tap', { trigger: params.trigger });
  let out = await botOffer(params.trigger).catch(() => null);
  if (out?.outcome === 'consent_required') {
    try {
      useProfile.getState().applyUser(await grantTelegramConsent(Platform.OS));
    } catch {
      toast.show('Не получилось открыть Telegram. Попробуй ещё раз.');
      return;
    }
    out = await botOffer(params.trigger).catch(() => null);
  }
  if (out?.outcome === 'nothing_to_offer') {
    toast.show(ceilingLine(params.trigger, params.until) ?? statusLine(useAccess.getState().features));
    return;
  }
  if (!out || out.outcome === 'unavailable' || !out.deep_link) {
    toast.show('Бот сейчас недоступен. Загляни позже.');
    return;
  }
  // Владелец 04.11 (D-189): сразу в Telegram, но не молча, иначе уход читается как сбой.
  toast.show('Открываю Telegram, там выберешь доступ');
  const before = accessStamp(useAccess.getState().features);
  useAccess.getState().awaitPayment();
  const sub = AppState.addEventListener('change', (next) => {
    if (next !== 'active') return;
    sub.remove();
    void useAccess
      .getState()
      .refresh()
      .then((f) => {
        const st = useAccess.getState();
        if (!f || st.awaitingSince == null || accessStamp(f) === before) return;
        st.clearAwait();
        const line = accessLine(f);
        toast.show(line ? line.replace(' до ', ' включён до ') : 'Доступ включён');
        haptics.arrive();
      });
  });
  try {
    await Linking.openURL(out.deep_link);
  } catch {
    sub.remove();
    useAccess.getState().clearAwait();
    toast.show('Не получилось открыть Telegram. Попробуй ещё раз.');
  }
}
