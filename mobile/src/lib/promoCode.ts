/**
 * D-151: ввод промокода на баллы. Чистые функции без нативных зависимостей, чтобы их брал jest.
 *
 * Сам код не хранится и не логируется нигде в клиенте: живёт только в поле шторки до её закрытия.
 * Нормализацию авторитетно делает бэк (он получает строку «как ввёл»), здесь она нужна лишь для
 * того, чтобы решить, можно ли уже нажимать «Активировать».
 */

/** Сколько значимых символов (без пробелов и дефисов) нужно, чтобы кнопка ожила. */
export const PROMO_MIN_SIGNIFICANT = 12;
/** Потолок длины поля, вместе с дефисами. */
export const PROMO_MAX_LENGTH = 20;

/** Значимая часть кода: без пробелов и дефисов (включая типографские), в верхнем регистре. */
export function normalizePromoCode(raw: string): string {
  return raw.replace(/[\s\-‐-―−]/g, '').toUpperCase();
}

/** Кнопка «Активировать» доступна, когда значимых символов хватает. */
export function isPromoCodeReady(raw: string): boolean {
  return normalizePromoCode(raw).length >= PROMO_MIN_SIGNIFICANT;
}

/** Что кладём в поле на каждое нажатие: верхний регистр и не длиннее потолка. */
export function sanitizePromoInput(raw: string): string {
  return raw.toUpperCase().slice(0, PROMO_MAX_LENGTH);
}
