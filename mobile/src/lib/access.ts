import AsyncStorage from '@react-native-async-storage/async-storage';

import { formatDayMonth } from './format';
import type { Features, OfferTrigger } from '../types/features';

/**
 * Доступ на 30 дней (SWAP 2.0, волна 6): общие слова для «Сегодня», профиля и тостов. Подписи
 * действий по платформам живут в `lib/payments` (`ACCESS_COPY`): на Android — оплата в приложении,
 * на iOS — бот, без слов про оплату и тарифы (таблица 3.4).
 */

export function planName(plan: 'basic' | 'pro'): string {
  return plan === 'pro' ? 'Pro' : 'Basic';
}

/** «Basic до 12 ноября» — статус без цены, одинаковый на обеих платформах. */
export function accessLine(f: Features | null): string | null {
  if (!f || f.plan === 'free' || !f.period_end) return null;
  return `${planName(f.plan)} до ${formatDayMonth(f.period_end)}`;
}

/** «Потом до 12 декабря» — оплаченный вперёд срок. */
export function nextLine(f: Features | null): string | null {
  if (!f?.next_plan || !f.next_period_end) return null;
  const same = f.plan === f.next_plan;
  return `Потом ${same ? '' : `${planName(f.next_plan)} `}до ${formatDayMonth(f.next_period_end)}`;
}

/** «Pro до 12 ноября. Потом до 12 декабря»: предложить нечего (Pro со следующим сроком). Статус
 *  без слов про оплату — строка идёт и в iOS-бандл. */
export function statusLine(f: Features | null): string {
  return [accessLine(f), nextLine(f)].filter(Boolean).join('. ') || 'Доступ уже есть';
}

/** Остаток примерок: бюджет периода плюс пакеты (BA: иначе после бюджета «0», а примерка идёт). */
export function tryonsLeft(f: Features | null): number | null {
  if (!f) return null;
  return f.tryon_left + f.tryon_wallet;
}

export type AccessParams = {
  trigger: OfferTrigger;
  photo?: string | null;
  /** Когда откроется следующая пересборка мудборда: покажем на экране, а не на кнопке. */
  until?: string | null;
};

/** Pro на потолке, продавать нечего (D-189): что сказать. iOS — тостом, Android — заголовком. */
export function ceilingLine(trigger: OfferTrigger, until?: string | null): string | null {
  if (trigger === 'stylist') return 'Нить ответит завтра';
  if (trigger === 'mood') return until ? `Следующая пересборка ${formatDayMonth(until)}` : 'Пересборки этой недели уже нарисованы';
  return null;
}

const ENDING_HIDDEN_KEY = 'access:ending:hidden';

function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
}

/** Плашка конца срока (B1) закрыта крестиком сегодня — до завтра её нет. */
export async function endingHiddenToday(): Promise<boolean> {
  try {
    return (await AsyncStorage.getItem(ENDING_HIDDEN_KEY)) === today();
  } catch {
    return false;
  }
}

export async function hideEndingToday(): Promise<void> {
  try {
    await AsyncStorage.setItem(ENDING_HIDDEN_KEY, today());
  } catch {
    // нет хранилища — плашка вернётся при следующем заходе, это не сбой
  }
}
