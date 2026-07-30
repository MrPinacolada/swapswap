import { Alert, Linking, Platform } from 'react-native';

import { ApiClientError } from '../api/client';
import { getTelegramLinkToken, grantTelegramConsent } from '../api/telegram';
import { useProfile } from '../store/profile';
import { useTelegram } from '../store/telegram';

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
  // Consent-чекпойнт (зеркало D-73): трансграничка называется своими словами до перехода.
  return new Promise((resolve) => {
    Alert.alert(
      'Подключить Telegram?',
      'Откроем чат с ботом — он напишет, когда зачислится оплата или закончатся примерки, ' +
        'и подарит +5 примерок за подключение.\n\nTelegram — зарубежный сервис: продолжая, ' +
        'ты соглашаешься на передачу технической метки чата и фактов событий (без имени, ' +
        'номера и переписки). Подробнее — в Политике конфиденциальности. Отключить можно ' +
        'в любой момент в профиле.',
      [
        { text: 'Не сейчас', style: 'cancel', onPress: () => resolve(false) },
        { text: 'Подключить', onPress: () => void proceed().then(resolve) },
      ],
    );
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
  return new Promise((resolve) => {
    Alert.alert(
      'Включить уведомления в Telegram?',
      'Ты уже вошёл через нашего бота, так что подключать ничего не нужно. Он напишет, когда ' +
        'зачислится оплата или закончатся примерки, и подарит +5 примерок.\n\nTelegram — ' +
        'зарубежный сервис: продолжая, ты соглашаешься на передачу технической метки чата и ' +
        'фактов событий (без имени, номера и переписки). Отключить можно в любой момент.',
      [
        { text: 'Не сейчас', style: 'cancel', onPress: () => resolve(false) },
        {
          text: 'Включить',
          onPress: () => {
            grantTelegramConsent(Platform.OS)
              .then((me) => {
                useProfile.getState().applyUser(me);
                useTelegram.getState().markNotify(true);
                showToast?.('Уведомления включены');
                resolve(true);
              })
              .catch(() => {
                showToast?.('Не получилось. Попробуй ещё раз.');
                resolve(false);
              });
          },
        },
      ],
    );
  });
}
