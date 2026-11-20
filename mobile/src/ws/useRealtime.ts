import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect } from 'react';

import { reportAppMetricaEvent } from '../lib/appMetrica';
import { formatDayMonth } from '../lib/format';
import { haptics } from '../lib/haptics';
import type { RootStackParamList } from '../navigation/types';
import { ensureFreshAccess, useAuth } from '../store/auth';
import { useEvents } from '../store/events';
import { useFeedbackUnread } from '../store/feedback';
import { useToast } from '../store/toast';
import { useCredits } from '../store/credits';
import { useAccess } from '../store/access';
import { useMoodLive } from '../store/moodLive';
import { useStyleTab } from '../store/styleTab';
import { applyStylistAnswer, applyStylistFailed, applyStylistStatus, catchUpStylist } from '../store/stylist';
import { navigationRef } from '../navigation/ref';
import type { StylistFailure, StylistMessage, StylistStep } from '../types/stylist';
import type { CollageStep } from '../types/style';

import { connectWs, disconnectWs, onWsMessage } from './socket';

/** Разбор событий сокета по сторам. Смонтирован один раз во вкладках (они есть только у вошедшей).
 *
 * `connect: false` — сокетом владеет корень (SWAP 2.0, `useWsConnection`: вход слушает
 * `look:tryon_*` ещё до вкладок, `08-wave1-spec.md` §2.4); здесь остаётся только разбор событий. */
export function useRealtime({ connect = true }: { connect?: boolean } = {}): void {
  const token = useAuth((s) => s.accessToken);
  const showToast = useToast((s) => s.show);
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();

  useEffect(() => {
    if (!token) return;
    // B-79: сокету передаём не снимок токена, а доступ к живому. Переподключение по бэкоффу
    // обязано брать АКТУАЛЬНЫЙ access (эффект пересоздаётся только на смене токена в сторе, а
    // рукопожатие отбивают раньше) и уметь его обновить тем же одиночным рефрешем, что и REST.
    if (connect) {
      connectWs({
        current: () => useAuth.getState().accessToken,
        ensureFresh: ensureFreshAccess,
      });
    }
    const off = onWsMessage((msg) => {
      switch (msg.type) {
        case 'billing:credited': {
          // D-55: оплата пакета зачислена (webhook ЮKassa) — празднуем без рефреша. Кошельки
          // независимы: wallet говорит, что именно купили (примерки или образы).
          const credits = typeof msg.credits === 'number' ? msg.credits : 0;
          const unit = msg.wallet === 'look' ? 'образов' : 'примерок';
          // Держим локальный баланс в актуальном виде: событие несёт итоговый остаток.
          if (typeof msg.balance === 'number') {
            useCredits.getState().set(msg.wallet === 'look' ? 'look' : 'tryon', msg.balance);
          }
          showToast(credits > 0 ? `Зачислено ${credits} ${unit} ✅` : 'Оплата прошла ✅');
          haptics.arrive(); // мягкое «пришло», НЕ пик (haptic grammar: moment зарезервирован)
          break;
        }
        // Волна 6 (2.5): доступ на 30 дней включился — тост с тарифом и датой (в пуше их нет: D-129),
        // свежий `features`; экран оплаты или бота закроется сам по смене доступа.
        case 'access:granted': {
          const plan = msg.plan === 'pro' ? 'Pro' : 'Basic';
          const end = typeof msg.period_end === 'string' ? formatDayMonth(msg.period_end) : '';
          const start = typeof msg.starts_at === 'string' ? formatDayMonth(msg.starts_at) : '';
          useAccess.getState().clearAwait();
          void useAccess.getState().refresh();
          reportAppMetricaEvent('access_paid'); // SPEC-0-1, 1.6; без параметров и суммы
          showToast(
            // Без «оплачен»: файл общий и едет в iOS-бандл, где слов про оплату нет (security L-6).
            msg.stacked === true && start
              ? `${plan} с ${start} до ${end}`
              : `${plan} включён${end ? ` до ${end}` : ''}`,
          );
          haptics.arrive();
          break;
        }
        case 'access:revoked':
          // Возврат денег закрыл срок: «Сегодня» и профиль перечитают доступ. Тоста нет — как у
          // возврата пакета, про деньги с ней говорит владелец (бот уже написал).
          void useAccess.getState().refresh();
          break;
        case 'billing:refunded': {
          // Возврат денег снял примерки с баланса (D-76). Экран обязан это показать: иначе
          // человек видит примерки, которых у него уже нет, и упирается в 402 на ровном месте.
          // Тоста нет намеренно — про возврат денег с ним говорит владелец, а не всплывашка.
          if (typeof msg.balance === 'number') {
            useCredits.getState().set(msg.wallet === 'look' ? 'look' : 'tryon', msg.balance);
          }
          break;
        }
        // Волна 4 (6.5): Нить. Ответ кладём в переписку; не на экране Нити — тост «Нить ответила ›»
        // и точка на розе (её считает стор по последнему увиденному).
        case 'stylist:answer': {
          const message = msg.message as StylistMessage | undefined;
          if (!message || typeof message.id !== 'number') break;
          applyStylistAnswer(message);
          if (navigationRef.getCurrentRoute()?.name !== 'Stylist') {
            showToast('Нить ответила', {
              variant: 'action',
              onPress: () => navigation.navigate('Stylist', { entry: 'push' }),
            });
          }
          break;
        }
        case 'ws:open':
          void catchUpStylist();
          break;
        case 'stylist:status':
          if (typeof msg.message_id === 'number' && typeof msg.step === 'string') {
            applyStylistStatus(msg.message_id, msg.step as StylistStep);
          }
          break;
        case 'stylist:failed':
          if (typeof msg.message_id === 'number' && typeof msg.reason === 'string') {
            applyStylistFailed(msg.message_id, msg.reason as StylistFailure);
          }
          break;
        // Волна 5 (1.4, 9.1): коллаж мудборда. Шаг и итог — экрану сборки; готовый коллаж, пока
        // она на другом экране, — тост с переходом (пуша в открытом приложении нет).
        case 'mood:progress':
          if (typeof msg.build_id === 'number' && typeof msg.step === 'string') {
            useMoodLive.getState().push({ buildId: msg.build_id, kind: 'progress', step: msg.step as CollageStep, error: null });
          }
          break;
        // Мудборд v4: замысел готов (названия трёх) и готов очередной мудборд — экран тройки
        // перечитывает состояние сразу, не дожидаясь опроса.
        case 'mood:plan':
        case 'mood:board':
          if (typeof msg.build_id === 'number') {
            useMoodLive.getState().push({
              buildId: msg.build_id,
              kind: 'progress',
              step: msg.type === 'mood:plan' ? 'plan' : 'draw',
              error: null,
            });
          }
          break;
        case 'mood:ready':
        case 'mood:failed': {
          if (typeof msg.build_id !== 'number') break;
          const ready = msg.type === 'mood:ready';
          useMoodLive.getState().push({
            buildId: msg.build_id,
            kind: ready ? 'ready' : 'failed',
            step: null,
            error: typeof msg.error === 'string' ? msg.error : null,
          });
          void useStyleTab.getState().refresh();
          const here = navigationRef.getCurrentRoute()?.name;
          if (here !== 'MoodResult' && here !== 'Onboarding2') {
            showToast(ready ? 'Мудборды готовы' : 'Мудборды не нарисовались. Ответы сохранены.', {
              variant: 'action',
              onPress: () => navigation.navigate('MoodResult'),
            });
          }
          break;
        }
        case 'feedback:replied':
          // D-72: команда ответила на обращение. В кадре только идентификаторы — текста ответа
          // тут нет и не нужно: точка ведёт в историю, а история и есть источник правды.
          // Экран, если он открыт, перечитает первую страницу по бампу этого же стора.
          useFeedbackUnread.getState().onReplied();
          break;
        case 'event:published':
        case 'event:updated':
          // D-49: новое или изменённое событие в её городе — обновить очередь объявлений. Полноэкранный
          // показ не всплывает от кадра сокета поверх чужого потока (ux-гейт).
          void useEvents.getState().refresh(false);
          break;
        case 'event:cancelled':
        case 'event:ended':
          // Drop it from the banner + overlay queue immediately (no poll wait).
          useEvents.getState().removeEvent(Number(msg.event_id));
          break;
        default:
          break;
      }
    });
    return () => {
      off();
      if (connect) disconnectWs();
    };
  }, [connect, token, showToast, navigation]);
}
