import { useState } from 'react';
import { Linking } from 'react-native';

import { telegramTicket } from '../api/auth';
import { ApiClientError } from '../api/client';
import { confirmDialog } from '../store/dialog';

/**
 * D-73: телеграм-выход, когда код не доехал. Один флоу на два экрана входа.
 *
 * Раньше он жил целиком внутри `CodeScreen`, и этого хватало, пока единственным сбоем считался
 * «звонок не дошёл». Инцидент 18.08 показал второй, грубее: провайдер лежал тридцать секунд,
 * `request-code` отвечал 502 — и человек оставался на экране НОМЕРА, где выхода не было.
 * Кнопка существовала, но за дверью, которая не открылась.
 *
 * Вынесено в общий хук, а не скопировано: внутри текст согласия на передачу номера в зарубежный
 * сервис, прошедший legal-гейт. Две его копии однажды разъехались бы — и разъехалась бы та,
 * которую показывают реже, то есть как раз аварийная.
 */
export function useTelegramCodeFallback(phone: string, onError: (message: string) => void) {
  const [tgBusy, setTgBusy] = useState(false);

  const open = async () => {
    setTgBusy(true);
    try {
      const r = await telegramTicket({ phone });
      await Linking.openURL(r.deep_link);
    } catch (e) {
      onError(
        e instanceof ApiClientError
          ? e.message
          : 'Не получилось открыть Telegram. Попробуй ещё раз.',
      );
    } finally {
      setTgBusy(false);
    }
  };

  /**
   * Согласие — отдельным явным шагом (conclusive action), а не мелким шрифтом: экран согласий на
   * этом этапе ещё недоступен. Код бот пришлёт только после сверки контакта, вводится он руками
   * (149-ФЗ: без авто-логина). Текст не менять без legal-гейта.
   */
  const askTgConsent = () => {
    void confirmDialog({
      title: 'Код в Telegram',
      body: 'Откроем чат с ботом @swap_app_bot — он попросит поделиться номером, сверит его и пришлёт код.\n\nTelegram — зарубежный сервис: продолжая, ты соглашаешься на передачу номера для сверки (подробнее — в Политике конфиденциальности).',
      confirmLabel: 'Открыть Telegram',
      danger: false,
    }).then((yes) => {
      if (yes) void open();
    });
  };

  return { tgBusy, askTgConsent };
}
