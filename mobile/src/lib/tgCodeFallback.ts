import { useEffect, useRef, useState } from 'react';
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
/** Пауза между запросами тикета на сервере (`tg_code_service._TICKET_COOLDOWN_SEC`). */
const COOLDOWN_SEC = 30;

export function useTelegramCodeFallback(phone: string, onError: (message: string) => void) {
  const [tgBusy, setTgBusy] = useState(false);
  /**
   * Сколько секунд кнопка ещё заблокирована.
   *
   * Owner-инцидент 2026-08-24: человек, которому не дошли ни звонок, ни SMS, тапал эту кнопку
   * раз в четыре секунды. Сервер отбивал по 30-секундной паузе, а она тапала дальше — и за пару
   * минут сожгла суточный лимит на свой единственный работающий канал. Полтора часа не могла
   * войти. Отсчёт нужен не для красоты: пока кнопка молча тапается, человек будет её тапать.
   */
  const [cooldownLeft, setCooldownLeft] = useState(0);
  const until = useRef(0);

  useEffect(() => {
    if (cooldownLeft <= 0) return;
    const t = setInterval(() => {
      const left = Math.max(0, Math.ceil((until.current - Date.now()) / 1000));
      setCooldownLeft(left);
      if (left === 0) clearInterval(t);
    }, 500);
    return () => clearInterval(t);
  }, [cooldownLeft]);

  const startCooldown = (sec: number) => {
    until.current = Date.now() + sec * 1000;
    setCooldownLeft(sec);
  };

  const open = async () => {
    setTgBusy(true);
    try {
      const r = await telegramTicket({ phone });
      startCooldown(COOLDOWN_SEC); // ушли в Telegram — кнопка гаснет до следующей попытки
      await Linking.openURL(r.deep_link);
    } catch (e) {
      if (e instanceof ApiClientError && e.code === 'tg_cooldown') {
        // Сервер знает точный остаток (мог перезапуститься экран) — вынимаем число из текста,
        // а если формат сменится, честно откатываемся на полный интервал.
        const m = /(\d+)/.exec(e.message);
        startCooldown(m ? Number(m[1]) : COOLDOWN_SEC);
      }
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

  return { tgBusy, askTgConsent, cooldownLeft };
}
