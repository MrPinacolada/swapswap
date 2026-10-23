import { useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useEffect } from 'react';

import { getIncomingRequests } from '../api/deals';
import { formatDayMonth, pointsLabel } from '../lib/format';
import { haptics } from '../lib/haptics';
import type { RootStackParamList } from '../navigation/types';
import { ensureFreshAccess, useAuth } from '../store/auth';
import { useChatBridge } from '../store/chat';
import { useDeals } from '../store/deals';
import { useEvents } from '../store/events';
import { useFavoritesSignal } from '../store/favorites';
import { useFeedbackUnread } from '../store/feedback';
import { usePoints } from '../store/points';
import { useSignatureMoment } from '../store/signatureMoment';
import { useToast } from '../store/toast';
import { useCredits } from '../store/credits';
import { useAccess } from '../store/access';
import { useMoodLive } from '../store/moodLive';
import { useStyleTab } from '../store/styleTab';
import { applyStylistAnswer, applyStylistFailed, applyStylistStatus, catchUpStylist } from '../store/stylist';
import { navigationRef } from '../navigation/ref';
import type { ChatMessage, TrustProfile } from '../types/deal';
import type { StylistFailure, StylistMessage, StylistStep } from '../types/stylist';
import type { CollageStep } from '../types/style';

import { connectWs, disconnectWs, onWsMessage } from './socket';

/** Connect the WS while signed in and route server events into the stores.
 * Mounted once inside the tabs (which only render when signed in).
 *
 * `connect: false` — сокетом владеет корень (SWAP 2.0, `useWsConnection`: вход слушает
 * `look:tryon_*` ещё до вкладок, `08-wave1-spec.md` §2.4); здесь остаётся только разбор событий. */
export function useRealtime({ connect = true }: { connect?: boolean } = {}): void {
  const token = useAuth((s) => s.accessToken);
  const onRequested = useDeals((s) => s.onRequested);
  const reconcile = useDeals((s) => s.reconcile);
  const bumpFavorites = useFavoritesSignal((s) => s.bump);
  const pushMessage = useChatBridge((s) => s.pushMessage);
  const pushStatus = useChatBridge((s) => s.pushStatus);
  const pushReminder = useChatBridge((s) => s.pushReminder);
  const pushRead = useChatBridge((s) => s.pushRead);
  const showToast = useToast((s) => s.show);
  const refreshPoints = usePoints((s) => s.refresh);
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
    // A: pull requests that arrived while I was offline (deal:requested WS is live-only) so the
    // accept-card surfaces them on (re)connect. RECONCILE (not append) so requests that were
    // accepted/declined/removed server-side also drop off → no stuck phantom card.
    void getIncomingRequests().then(reconcile).catch(() => undefined);
    const off = onWsMessage((msg) => {
      const dealId = Number(msg.deal_id);
      switch (msg.type) {
        case 'deal:requested': {
          // someone tapped «Хочу забрать» on my item → queue it for the accept-card (D-18). created_at
          // + requester.deal_count come on the event so it matches the /deals/incoming fetch (D-39).
          const itemTitle = String(msg.item_title ?? '');
          onRequested({
            deal_id: dealId,
            item_id: Number(msg.item_id),
            item_title: itemTitle,
            created_at: String(msg.created_at ?? ''),
            requester: msg.requester as TrustProfile,
          });
          // B-35: high-salience actionable toast on top of the persistent «Сделки» badge. Copy from
          // the LIVE pending count post-update — single names it, a burst just points at «Сделки» (no
          // raw count: Russian numeral agreement; the badge carries the number). No requester PII in
          // the ambient toast; tap NAVIGATES only (B-18: never present() the card from a WS frame).
          const pendingCount = useDeals.getState().pending.length;
          const copy =
            pendingCount > 1 ? 'Есть новые заявки, глянь в «Сделках»' : `Хотят забрать «${itemTitle}»`;
          showToast(copy, {
            variant: 'action',
            onPress: () => {
              useDeals.getState().setFavTab('deals'); // jump the «Избранное» segment to «Сделки»
              navigation.navigate('Tabs', { screen: 'Favorites' });
            },
          });
          haptics.arrive(); // ambient «кто-то хочет твою вещь» — soft, NOT the peak (#30)
          // Бейдж обновлялся, а САМ список сделок — нет (пуст до перезагрузки): бампаем.
          useDeals.getState().bumpList();
          break;
        }
        case 'item:available':
          // a deal I wasn't part of fell through → the item is back; refresh my favorites
          bumpFavorites();
          showToast('Вещь снова доступна — успей забрать.');
          break;
        case 'item:watched':
          // §7 newcomer signal: my item got its FIRST favorite → break the «выложила и молчок»
          // silence with a gentle, one-shot nudge (server fires it once). haptics.arrive() (soft
          // social), never the moment() peak — that's reserved for #37/#13 (haptic grammar).
          showToast('Кто-то присматривается к твоей вещи 👀');
          haptics.arrive();
          break;
        case 'deal:accepted':
          // #37 «Тебя выбрали» — the receiver's dopamine peak → full-screen ceremony (replaces the
          // old toast). haptics.moment() fires in the HOST on present (synced to the reveal, and
          // deferred until the app is foregrounded / the moment is off the queue), NOT here.
          // deal:accepted is receiver-only, so no role check is needed.
          useSignatureMoment.getState().enqueue({ kind: 'chosen', dealId });
          // Анимация шла, а строка сделки не переходила в «Договорились» до перезагрузки.
          useDeals.getState().bumpList();
          break;
        case 'deal:declined': {
          // Тост прилетает по сокету на ЛЮБОЙ экран — человек может быть в ленте, в чате, в
          // профиле. «Эту вещь» там указывает в пустоту, поэтому вещь называем (owner
          // 2026-08-10). Сервер шлёт название там, где вещь и так загружена; на идемпотентном
          // повторе его нет — тогда формулировка без указания на конкретный предмет.
          const declinedTitle = String(msg.item_title ?? '').trim();
          showToast(
            declinedTitle
              ? `«${declinedTitle}» пока не отдают. Загляни в ленту за другими.`
              : 'По одной из твоих заявок отказ. Загляни в ленту за другими.',
          );
          useDeals.getState().bumpList(); // REQUESTED-строка получателя умерла — обновить список
          break;
        }
        case 'deal:giver_confirmed':
          // Маша подтвердила «Я отдала» → arm the receiver's «Я забрала»
          pushStatus(dealId, 'GIVER_CONFIRMED');
          break;
        case 'deal:completed': {
          pushStatus(dealId, 'COMPLETED');
          void refreshPoints(); // keep the displayed balance in sync (never derive the peak from it)
          // #13 «Вещь дома, +N» — the GIVER's reward peak. The backend now stamps `role` (per
          // recipient) and, for the giver, the `credit` amount on the frame, so role + N are
          // authoritative — no race-prone balance diff. Only the giver celebrates; the receiver
          // (who just tapped «Я забрала») gets a light ack.
          if (msg.role === 'giver') {
            const credit = typeof msg.credit === 'number' ? msg.credit : 0;
            const res = useSignatureMoment.getState().enqueue({ kind: 'itemHome', dealId, credit });
            if (res === 'downgraded') showToast(`Вещь дома! +${pointsLabel(credit)}`); // capped repeat
          } else {
            showToast('Сделка завершена.');
          }
          break;
        }
        case 'deal:disputed':
          pushStatus(dealId, 'DISPUTED');
          showToast('Открыт спор по сделке. С ним разберётся модератор.');
          break;
        case 'deal:post_dispute_resolved':
          // D-59: вердикт модератора по пост-спору (сделка остаётся COMPLETED). Деньги двигались
          // только при FRAUD_CONFIRMED (возврат получателю, списание гиверу) → баланс и строка
          // сделки должны обновиться live, не дожидаясь focus-перезагрузки списка.
          void refreshPoints();
          useDeals.getState().bumpList();
          if (msg.role === 'receiver') {
            showToast(
              msg.outcome === 'FRAUD_CONFIRMED'
                ? 'Спор решён в твою пользу — баллы возвращены.'
                : 'Модератор рассмотрел спор: возврат не подтверждён.',
            );
          } else {
            // Гиверу — нейтрально: реплики гивера на альфе нет by design (D-59, owner «2 - Б»).
            showToast('Модератор рассмотрел спор по сделке.');
          }
          break;
        case 'deal:cancelled':
          // T4a/T4b/T5/cascade/T1d → the deal ended; reflect it + refresh held points.
          // T1d (D-97): отзыв заявки получателем прилетает giver'у ЭТИМ событием — заявку надо
          // снять и из очереди accept-карточек, иначе бейдж «Сделки N» указывает в пустоту
          // (ревью D-97; NaN/чужой deal_id фильтр просто не найдёт — безвредно).
          useDeals.getState().dismiss(dealId);
          pushStatus(dealId, 'CANCELLED');
          void refreshPoints();
          break;
        case 'deal:reminder':
          // T+4/24/48/71ч nudge to confirm receipt (D-26)
          pushReminder(dealId, String(msg.text ?? ''));
          break;
        case 'deal:read': {
          // D-174: собеседник прочитал — только тихая смена галки на открытом экране чата. Ни
          // тоста, ни вибрации: «она прочитала» как уведомление и есть то давление, от которого
          // предостерегал D-110 (UX-гейт). Закрытый экран событие роняет: история при открытии
          // приходит с флагами.
          const upTo = Number(msg.read_up_to);
          if (Number.isFinite(upTo) && upTo > 0) pushRead(dealId, upTo);
          break;
        }
        case 'deal:message': {
          pushMessage(dealId, msg.message as ChatMessage);
          // D-110: до этой правки входящее сообщение не давало НИКАКОГО сигнала — бридж держит
          // только последнее сообщение и роняет его, если экран чата не смонтирован (жалоба
          // владельца 2026-08-19).
          //
          // Свои же сообщения по WS не возвращаются, поэтому фильтра по автору здесь не нужно.
          // А вот если открыт чат ИМЕННО этой сделки — молчим: человек видит сообщение живьём,
          // тост поверх него и счётчик, который тут же гаснет, были бы шумом.
          if (useChatBridge.getState().activeDealId === dealId) break;
          useDeals.getState().bumpUnread(dealId);
          // Текста сообщения в тосте НЕТ намеренно (прецедент строкой выше: «No requester PII in
          // the ambient toast»). Чат сделки — это адрес, время встречи, бытовые детали; телефон
          // может лежать открытым на людях. Говорим факт и ведём в переписку.
          // Ведём в СПИСОК сделок, а не прямо в чат: маршрут `DealChat` принимает объект сделки
          // целиком, а у WS-кадра его нет — тащить его догрузкой из обработчика тоста значит
          // городить async в жесте. В списке человека встречает счётчик на нужной строке, то есть
          // цель тоста достигнута. Ровно тот же приём, что у тоста «Хотят забрать» выше.
          showToast('Новое сообщение в сделке', {
            variant: 'action',
            onPress: () => {
              useDeals.getState().setFavTab('deals');
              navigation.navigate('Tabs', { screen: 'Favorites' });
            },
          });
          haptics.arrive(); // мягкое «пришло», не пик — grammar lib/haptics
          break;
        }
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
          if (here !== 'MoodBuild' && here !== 'MoodResult') {
            showToast(ready ? 'Мудборд готов' : 'Мудборд не собрался. Ответы сохранены.', {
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
          // D-49: a new/updated announcement for my city → refresh the banner only. The first-time
          // full-screen enqueues on Feed mount/foreground (EventBanner), never from a WS push, so a
          // background nudge can't pop a takeover over another flow (ux-gate).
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
  }, [
    connect,
    token,
    onRequested,
    reconcile,
    bumpFavorites,
    pushMessage,
    pushStatus,
    pushReminder,
    pushRead,
    showToast,
    refreshPoints,
    navigation,
  ]);
}
