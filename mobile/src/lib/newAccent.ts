/**
 * Флаг SWAP 2.0 «новый акцент» (docs/research/new-accent-2026-10-13/07-wave0-spec.md §1.1).
 *
 * 2.0 строится рядом со старым приложением за этим флагом и выходит целиком новой нативной сборкой
 * (`runtimeVersion = appVersion`: JS 2.0 до сборок 0.1.x не доедет). Поэтому литерал переворачивается
 * в `true` только в сборке 2.0 (волна 8), а до тех пор любой экран 2.0 недостижим в прод-бандле.
 *
 * Бэк закрывает свои ручки 2.0 отдельно: `NEW_ACCENT_ENABLED` и allowlist (`NEW_ACCENT_USER_IDS`),
 * для остальных — 404 `not_found` (`api/deps.require_new_accent_enabled`).
 */

/**
 * Релизное значение. Литерал, а не вычисление: на него заперт тест (`newAccent.test.ts`), который
 * читает эту строку из исходника — переворот должен быть осознанной правкой в сборке 2.0, а не
 * побочным эффектом.
 */
const NEW_ACCENT_RELEASE = false;

/**
 * Дев-переключатель: `EXPO_PUBLIC_NEW_ACCENT=1` в `mobile/.env`. `__DEV__` обязателен: переменные
 * `EXPO_PUBLIC_*` впекаются в бандл на сборке, и без гарда оставленная в окружении переменная
 * включила бы 2.0 в проде. `typeof` — потому что в jest глобала `__DEV__` нет.
 */
const NEW_ACCENT_DEV =
  typeof __DEV__ !== 'undefined' && __DEV__ && process.env.EXPO_PUBLIC_NEW_ACCENT === '1';

export const NEW_ACCENT = NEW_ACCENT_RELEASE || NEW_ACCENT_DEV;

/**
 * Ответ ручки 2.0 «выключено»: бэк без флага и вне allowlist отвечает 404 `not_found`. Клиент обязан
 * жить как без 2.0, а не показывать «Не получилось загрузить» с «Повторить», которое не сработает
 * никогда. Транспорт и 5xx сюда не относятся — это сбой, а не выключенная функция.
 */
export function isNewAccentOffError(e: unknown): boolean {
  if (e == null || typeof e !== 'object') return false;
  const { status, code } = e as { status?: unknown; code?: unknown };
  return status === 404 && (code === undefined || code === 'not_found');
}
