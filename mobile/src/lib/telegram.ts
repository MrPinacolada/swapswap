import { Linking, Platform } from 'react-native';

import { ApiClientError } from '../api/client';
import { getTelegramLinkToken, grantTelegramConsent } from '../api/telegram';
import { confirmDialog } from '../store/dialog';
import { useProfile } from '../store/profile';
import { useTelegram } from '../store/telegram';
import { TG_NUDGES } from './tgNudge';

/** Обещание бонуса за бота — только там, где мы в бота зовём (TG_NUDGES): на Android касса в
 *  приложении, и «+2 примерки» с напоминаниями оттуда сняты (owner 2026-10-01). */
const BONUS_LINE = TG_NUDGES ? ' и подарит +2 примерки за подключение' : '';

/**
 * D-55 PR-B2: единый флоу «Подключить Telegram» из любой точки (профиль, лента, zero-экран).
 * Порядок жёсткий (FR-6): consent-чекпойнт (Цель 9, трансграничка) → грант → link-токен →
 * deep-link в бота. Возвращает true, если Telegram открыт (линковку подтвердит бот).
 */
export async function connectTelegram(
  _surface: 'profile' | 'feed_card' | 'zero_screen',
  showToast?: (msg: string) => void,
): Promise<boolean> {
  // Аналитика линковки — серверная (bot_linked/tg_link_*), клиентский трек не нужен.
  const consented = useProfile.getState().telegramConsent;
  const proceed = async (): Promise<boolean> => {
    try {
      if (!useProfile.getState().telegramConsent) {
        const me = await grantTelegramConsent(Platform.OS);
        useProfile.getState().applyUser(me);
      }
      const { deep_link } = await getTelegramLinkToken();
      await Linking.openURL(deep_link);
      return true;
    } catch (e) {
      showToast?.(
        e instanceof ApiClientError && e.message
          ? e.message
          : 'Не получилось открыть Telegram. Попробуй ещё раз.',
      );
      return false;
    }
  };

  if (consented) return proceed();
  return confirmTelegramConsent().then((yes) => (yes ? proceed() : false));
}

/** Consent-чекпойнт (зеркало D-73): трансграничка называется своими словами до перехода. Один
 *  диалог на все входы — профиль, лента, экран бота волны 6 (бриф 3.7: не галочка на экране). */
export function confirmTelegramConsent(): Promise<boolean> {
  return confirmDialog({
    title: 'Подключить Telegram?',
    body:
      'Откроем чат с ботом: он напишет, когда зачислится пополнение или закончатся примерки' +
      `${BONUS_LINE}.\n\nTelegram — зарубежный сервис: продолжая, ` +
      'ты соглашаешься на передачу технической метки чата и фактов событий (без имени, ' +
      'номера и переписки). Подробнее — в Политике конфиденциальности. Отключить можно ' +
      'в любой момент в профиле.',
    confirmLabel: 'Подключить',
    cancelLabel: 'Не сейчас',
    danger: false,
  });
}

/**
 * Чат с ботом уже известен — привязка появилась сама после входа по коду из Telegram (D-73).
 * Не хватает только согласия, поэтому никакого deep-link и прыжка в мессенджер: одна кнопка =
 * согласие (+бонус догоняет бэк). Возвращает true, если уведомления включены.
 */
export async function enableTelegramNotifications(
  showToast?: (msg: string) => void,
): Promise<boolean> {
  const yes = await confirmDialog({
    title: 'Включить уведомления в Telegram?',
    body:
      'Ты уже вошёл через нашего бота, так что подключать ничего не нужно. Он напишет, когда ' +
      `зачислится пополнение или закончатся примерки${BONUS_LINE}.\n\nTelegram — ` +
      'зарубежный сервис: продолжая, ты соглашаешься на передачу технической метки чата и ' +
      'фактов событий (без имени, номера и переписки). Отключить можно в любой момент.',
    confirmLabel: 'Включить',
    cancelLabel: 'Не сейчас',
    danger: false,
  });
  if (!yes) return false;
  try {
    const me = await grantTelegramConsent(Platform.OS);
    useProfile.getState().applyUser(me);
    useTelegram.getState().markNotify(true);
    showToast?.('Уведомления включены');
    return true;
  } catch {
    showToast?.('Не получилось. Попробуй ещё раз.');
    return false;
  }
}
