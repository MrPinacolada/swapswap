import type { User } from '../types/user';
import { api } from './client';

/** D-55 PR-B2 / D-65: подключение Telegram-бота. Привязка ≠ вход (149-ФЗ) — бот не логинит;
 * токен одноразовый (TTL 10 мин), выдаётся только после согласия (Цель 9). */

/** Point-of-use согласие на Telegram-канал; возвращает User с telegram_consent=true. */
export function grantTelegramConsent(platform?: string | null): Promise<User> {
  return api<User>('/users/me/telegram-consent', {
    method: 'POST',
    body: JSON.stringify({ platform: platform ?? null }),
  });
}

/** Одноразовый deep-link t.me/…?start=link_… (403 telegram_consent_required без согласия,
 * 429 на cooldown 30с / кап 10-день, 503 если бот выключен). */
export function getTelegramLinkToken(): Promise<{ deep_link: string }> {
  return api<{ deep_link: string }>('/users/me/telegram-link-token', { method: 'POST' });
}

/** linked — знаем ли чат; notifications_enabled — есть ли согласие писать в него.
 * Расходятся после входа через бота (D-73): привязка появляется сама, согласие — нет. */
export interface TelegramLinkStatus {
  linked: boolean;
  notifications_enabled: boolean;
}

export function getTelegramLinkStatus(): Promise<TelegramLinkStatus> {
  return api<TelegramLinkStatus>('/users/me/telegram-link');
}

/** Идемпотентная отвязка (204). Бот перестаёт писать сразу. */
export function unlinkTelegram(): Promise<void> {
  return api<void>('/users/me/telegram-link', { method: 'DELETE' });
}
