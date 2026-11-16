/**
 * Реферальная программа (D-132), мобильная часть — всё, что можно проверить без рендера:
 * текст приглашения, разбор ответа `/referrals/pending` и правило «молчание не значит согласие».
 *
 * ЗАЧЕМ ОТДЕЛЬНЫЙ ФАЙЛ. Обе поверхности (карточка в профиле и шторка подтверждения) держатся на
 * трёх правилах, каждое из которых ломается МОЛЧА — экран выглядит рабочим, а поведение уже
 * неверное. Здесь они заперты по одному, и тесты (`__tests__/referral.test.ts`) читают именно их,
 * а не разметку.
 */
import type { ReferralPending } from '../types/referral';

/** Текст, который уходит в мессенджер (волна 7, решение владельца 25.10): про образы на её фото,
 *  без награды. */
export const REFERRAL_SHARE_TEXT =
  'Смотри, в SWAP можно спросить ИИ-стилиста Нить, с чем носить вещь. Она соберёт образы и примерит их на твоём фото.';

/**
 * Текст И ссылка одной строкой в `message`.
 *
 * ⚠️ Поле `url` у `Share.share` не передаётся НИКОГДА. Если передать оба, iOS у части
 * activity-таргетов роняет `message` и отправляет голую ссылку, а Android `url` игнорирует вовсе.
 * Ломается молча: шторка открывается, отправка проходит, в чате оказывается не то.
 */
export function referralShareMessage(link: string, text: string = REFERRAL_SHARE_TEXT): string {
  return `${text}\n${link}`;
}

/**
 * Исход тапа по «Скинуть подруге».
 *
 * `opened` называется так, а не `shared`, намеренно: мы знаем только то, что системная шторка
 * ОТКРЫЛАСЬ. Отправил человек приглашение или закрыл шторку — неизвестно, и вида «отправлено»
 * у этого исхода поэтому нет (см. `runReferralShare`).
 */
export type ReferralShareOutcome = 'opened' | 'copied' | 'failed';

export interface ReferralShareDeps {
  /** `GET /referrals/me` за ссылкой. */
  getLink: () => Promise<string>;
  /** `Share.share({ message })`. Тип результата — `unknown` СПЕЦИАЛЬНО: разбирать его нечем. */
  share: (message: string) => Promise<unknown>;
  /** Тихий запасной путь. Зовётся, только если шторка не открылась вовсе. */
  copy: (text: string) => void;
  /** Текст перед ссылкой; без него — `REFERRAL_SHARE_TEXT`. */
  text?: string;
}

/**
 * Что происходит по кнопке приглашения. Вынесено из компонента ровно ради теста.
 *
 * ⚠️ РЕЗУЛЬТАТ ШТОРКИ ШЕРИНГА ИГНОРИРУЕТСЯ. Android возвращает `sharedAction` и тогда, когда
 * человек просто закрыл шторку, — тост «отправлено» врал бы в половине случаев. Поэтому успех
 * здесь один и называется «шторка открылась».
 *
 * Буфер обмена — запасной путь на случай, когда шторка не открылась (нет activity-таргетов,
 * отвалился нативный мост). Отдельной кнопки «Скопировать» на экране нет: два глагола под одним
 * действием читаются как два разных действия.
 */
export async function runReferralShare(deps: ReferralShareDeps): Promise<ReferralShareOutcome> {
  let link: string;
  try {
    link = await deps.getLink();
  } catch {
    return 'failed'; // ссылки нет — копировать нечего
  }

  const message = referralShareMessage(link, deps.text);
  try {
    await deps.share(message);
    return 'opened';
  } catch {
    // Шторка не открылась. Дальше — тихий запасной путь.
  }

  try {
    deps.copy(message);
    return 'copied';
  } catch {
    return 'failed';
  }
}

/**
 * Ждёт ли человека приглашение. Решает ТЕЛО ответа, а не имя в нём.
 *
 * ⚠️ Тонкое место, из-за которого приглашения тихо терялись бы. Бэк отдаёт `null` целиком, когда
 * ждать нечего, но при живой заявке отдаёт тело даже с пустым `referrer_name` — у пригласившей
 * может просто не быть имени в профиле (`schemas/referral.py`: «связь настоящая, а копия обойдётся
 * без имени»). Гейт по имени выкидывал бы ровно эти приглашения, и человек не увидел бы вопроса
 * никогда: спросить второй раз нам неоткуда.
 */
export function hasPendingReferral(pending: ReferralPending | null | undefined): boolean {
  return pending != null;
}

/**
 * Имя пригласившей из ответа `/referrals/pending`, либо `null`.
 *
 * Пустая строка и пробелы — тоже «нет имени»: заголовок начинается с имени, и « зовёт тебя»
 * без имени это не вопрос, а поломка. Безымянный случай несёт `referralPromptTitle` ниже.
 */
export function pendingReferrerName(pending: ReferralPending | null | undefined): string | null {
  const raw = pending?.referrer_name;
  if (typeof raw !== 'string') return null;
  const name = raw.trim();
  return name.length > 0 ? name : null;
}

/**
 * Копия шторки. Живёт здесь, а не в разметке, потому что у неё два вида (с именем и без) и оба
 * должны быть под тестом.
 */
export function referralPromptTitle(name: string | null): string {
  // «зовёт», а не «пригласила»: глагол настоящего времени в третьем лице не согласуется по роду,
  // поэтому заголовок одинаково верен и для Ани, и для Димы. Пола пригласившего у нас нет и
  // заводить его ради одной строки незачем.
  return name != null ? `${name} зовёт тебя в SWAP` : 'Тебя пригласили в SWAP';
}

export function referralPromptBody(name: string | null): string {
  return name != null
    ? 'Похоже, эту ссылку скинули тебе. Если имя незнакомое, выбери «Это не я», и мы про это приглашение забудем.'
    : 'Похоже, кто-то скинул тебе ссылку на SWAP. Если это ошибка, выбери «Это не я», и мы про это приглашение забудем.';
}

/** Как именно закрылась шторка «N зовёт тебя в SWAP». */
export type ReferralPromptExit =
  /** Нажата «Да, всё верно». */
  | 'confirm'
  /** Нажата «Это не я». */
  | 'decline'
  /** Крестик в углу шторки. */
  | 'close'
  /** Тап по затемнению за шторкой. */
  | 'backdrop'
  /** Системная «назад» на Android. */
  | 'hardware_back'
  /** Человек вышел из аккаунта, пока шторка висела. */
  | 'sign_out';

/**
 * Что отправить на бэк по исходу шторки. `null` — не отправлять НИЧЕГО.
 *
 * ⚠️ ЭТО ИНВАРИАНТ 2 СПЕКИ: молчание не конвертируется в начисление. Закрыл шторку, свернул
 * приложение, вышел из аккаунта — по умолчанию не происходит ничего, заявка тихо истекает по TTL
 * на бэке. Отказ обязан быть надёжной блокировкой, а не гонкой с воркером, поэтому «ничего не
 * нажал» и «нажал „Это не я“» — разные вещи и обе НЕ приводят к начислению.
 *
 * Правило живёт функцией, а не тремя `if` по компоненту, чтобы новый путь закрытия (а он
 * появится: свайп, таймер, deep-link) физически проходил через это место.
 */
export function referralCallFor(exit: ReferralPromptExit): 'confirm' | 'decline' | null {
  switch (exit) {
    case 'confirm':
      return 'confirm';
    case 'decline':
      return 'decline';
    default:
      return null;
  }
}

export interface ReferralAskGate {
  /** Сессия жива. */
  signedIn: boolean;
  /** Человек стоит на гейте согласий — приложения для него ещё нет. */
  consentRequired: boolean;
  /** На экране онбординг: шторка легла бы поверх первых слайдов. */
  onboarding: boolean;
  /** В этом запуске уже спрашивали сервер. */
  asked: boolean;
}

/**
 * Идти ли за `/referrals/pending`. Спрашиваем ОДИН раз за запуск и только у того, кто уже внутри
 * приложения: ручка авторизована, а до гейта согласий и онбординга показывать вопрос некуда.
 */
export function shouldFetchPendingReferral(gate: ReferralAskGate): boolean {
  return gate.signedIn && !gate.consentRequired && !gate.onboarding && !gate.asked;
}

