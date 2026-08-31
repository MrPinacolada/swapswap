/**
 * Что происходит по кнопке «Разрешить уведомления» — вынесено из компонента, чтобы это можно
 * было проверить тестом (D-129 §5.4).
 *
 * ПОЧЕМУ ЭТО ВАЖНО ИМЕННО ЗДЕСЬ. Праймер — единственная юридически несущая поверхность мобилки:
 * согласие по ст. 9 + ст. 12 152-ФЗ берётся ровно тут, ДО системного диалога и ДО запроса
 * токена. Пока порядок жил внутри `useCallback` в JSX-компоненте, его нельзя было проверить
 * ничем: мысленно убери строку с согласием — не покраснеет ни один тест, а передача случится
 * раньше основания, которым мы её оправдываем.
 *
 * Тесты на этот файл (`__tests__/pushPrimerFlow.test.ts`) держат три инварианта:
 * 1. согласие уходит РАНЬШЕ системного диалога;
 * 2. недоставленное согласие не теряется молча (флоу сообщает об этом, очередь — в
 *    `pushConsent.ts`);
 * 3. токен регистрируется только при выданном разрешении.
 */
import type { PushPermission } from './registerForPush';

export interface PrimerAllowDeps {
  /** Отправить согласие. `false` = не дошло (поставлено в очередь на досыл). */
  submitConsent: (platform: string) => Promise<boolean>;
  /** Показать системный диалог. */
  requestPermission: () => Promise<PushPermission>;
  /** Зарегистрировать токен устройства. Зовётся только при выданном разрешении. */
  register: () => void;
  platform: string;
}

export interface PrimerAllowResult {
  /** Терминальный исход для стора праймера. */
  outcome: 'granted' | 'denied_os';
  /** Дошло ли согласие до сервера с первой попытки. */
  consentSynced: boolean;
}

export async function runPrimerAllow(deps: PrimerAllowDeps): Promise<PrimerAllowResult> {
  // Согласие ПЕРВЫМ. Сбой сети здесь не блокирует диалог — сервер всё равно перечитывает флаг в
  // момент отправки и без него не пошлёт ничего (D-122), а недоставленное согласие досылается
  // при следующей регистрации токена.
  const consentSynced = await deps.submitConsent(deps.platform);
  const permission = await deps.requestPermission();
  const granted = permission === 'granted';
  if (granted) deps.register();
  return { outcome: granted ? 'granted' : 'denied_os', consentSynced };
}

/**
 * Доступна ли кнопка «Разрешить уведомления». Требование §5.4: без явно отмеченной галки
 * согласия нажать нельзя — иначе трансграничная передача пошла бы по молчанию.
 */
export function allowDisabled(input: { consent: boolean; busy: boolean }): boolean {
  return !input.consent || input.busy;
}
