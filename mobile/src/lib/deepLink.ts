/**
 * Диплинки `swap://` (D-175, спек `docs/research/tg-autopost-2026-10-07/README.md` §6.2, §6.4).
 * ЧИСТАЯ часть: разбор ссылки, запись «отложенной» ссылки на диск и её срок, когда можно вести,
 * когда показывать запасной образ. Без RN и без сети, под тестом `lib/__tests__/deepLink.test.ts`.
 * Исполнитель — `lib/deepLinkRuntime.ts`.
 *
 * Ссылки две, обе приходят со страницы `/open` лендинга (кнопка под постом в канале):
 * - `swap://look/<public_id>` — экран образа из поста;
 * - `swap://darom` — лента Даром (пост о сделке).
 * Всё прочее (голое `swap://`, ссылка дев-клиента Expo) — не наше и молча игнорируется.
 */
import type { PostLookSource } from '../types/shopApi';

export type DeepLink = { kind: 'look'; publicId: string } | { kind: 'darom' };

/** `public_id` у бэка — 10 символов base62; берём с запасом, но только base62. */
const PUBLIC_ID = /^[0-9A-Za-z]{4,32}$/;

/** `swap://look/<id>`, `swap://darom`; регистр схемы и хоста не важен, хвостовой `/`, query и
 *  якорь отбрасываются. Не наше — `null`. */
export function parseDeepLink(url: string | null | undefined): DeepLink | null {
  if (typeof url !== 'string') return null;
  const m = /^swap:\/\/\/?([^?#]*)/i.exec(url.trim());
  if (!m) return null;
  const parts = (m[1] ?? '').split('/').filter((p) => p.length > 0);
  const host = (parts[0] ?? '').toLowerCase();
  if (host === 'darom' && parts.length === 1) return { kind: 'darom' };
  if (host === 'look' && parts.length === 2) {
    let id = parts[1] ?? '';
    try {
      id = decodeURIComponent(id);
    } catch {
      return null;
    }
    return PUBLIC_ID.test(id) ? { kind: 'look', publicId: id } : null;
  }
  return null;
}

// ─── Отложенная ссылка (§6.2 п. 2) ───────────────────────────────────────────────────────────

/** Ссылка пришла, а вести некуда (не вошла, гейт согласия, онбординг): храним 3 дня. */
export const PENDING_LINK_TTL_MS = 3 * 24 * 60 * 60 * 1000;
export const PENDING_LINK_KEY = 'swap.deeplink.pending';

/** Откуда ссылка: открыта снаружи или пришла отложенным диплинком AppMetrica. */
export type PendingSource = Extract<PostLookSource, 'link' | 'deferred'>;

export interface PendingLink {
  link: DeepLink;
  source: PendingSource;
  savedAt: number;
}

export function encodePendingLink(link: DeepLink, source: PendingSource, now: number): string {
  return JSON.stringify({ v: 1, link, source, savedAt: now });
}

/** Запись с диска → ссылка, если она наша, цела и не старше 3 дней. Время из будущего (часы
 *  перевели назад) тоже считаем порчей: иначе запись прожила бы сколько угодно. */
export function decodePendingLink(raw: string | null | undefined, now: number): PendingLink | null {
  if (!raw) return null;
  let r: unknown;
  try {
    r = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof r !== 'object' || r === null) return null;
  const x = r as Record<string, unknown>;
  if (x.v !== 1 || typeof x.savedAt !== 'number' || !Number.isFinite(x.savedAt)) return null;
  const age = now - x.savedAt;
  if (age < 0 || age > PENDING_LINK_TTL_MS) return null;
  const source: PendingSource = x.source === 'deferred' ? 'deferred' : 'link';
  const l = x.link as Record<string, unknown> | null | undefined;
  if (l?.kind === 'darom') return { link: { kind: 'darom' }, source, savedAt: x.savedAt };
  if (l?.kind === 'look' && typeof l.publicId === 'string' && PUBLIC_ID.test(l.publicId)) {
    return { link: { kind: 'look', publicId: l.publicId }, source, savedAt: x.savedAt };
  }
  return null;
}

// ─── Можно ли вести прямо сейчас ─────────────────────────────────────────────────────────────

/** Экраны, поверх которых ссылку не открываем: вход, сплэш, гейт согласия, онбординг. Ссылка
 *  ждёт, пока человек их пройдёт, и открывается сама. */
const BLOCKING_ROUTES = new Set(['Splash', 'Phone', 'Code', 'ConsentGate', 'Onboarding']);

export interface GateInput {
  navigatorReady: boolean;
  signedIn: boolean;
  hydrated: boolean;
  consentRequired: boolean;
  /** Имя верхнего маршрута КОРНЕВОГО стека (`Tabs`, `ShopProduct`, `Onboarding`…). */
  rootRoute: string | null | undefined;
}

export function canRouteNow(g: GateInput): boolean {
  if (!g.navigatorReady || !g.signedIn || !g.hydrated || g.consentRequired) return false;
  if (!g.rootRoute) return false;
  return !BLOCKING_ROUTES.has(g.rootRoute);
}

// ─── Запасной показ новой пользовательнице (§6.2 п. 3–4) ─────────────────────────────────────

/** Флаг на устройстве: проверка «пришла из канала?» уже была. Один раз на установку. */
export const ARRIVAL_DONE_KEY = 'swap.deeplink.arrivalDone';

export interface ArrivalInput {
  /** Флаг `ARRIVAL_DONE_KEY` уже стоит. */
  deviceDone: boolean;
  /** Есть отложенная ссылка: она важнее догадки (п. 2 перед п. 4). */
  hasPending: boolean;
  /** Номер зарегистрирован в этой сессии (`TokenOut.is_new_user`). */
  isNewUser: boolean;
  /** `/users/me` уже ответил. */
  profileLoaded: boolean;
  /** Аккаунт моложе суток по серверу (`onboarding_existing === false`). */
  accountNew: boolean;
}

/**
 * `skip` — показывать нечего (флаг стоит, есть ссылка, аккаунт старый); `wait` — возраст аккаунта
 * ещё неизвестен, решаем на следующем `/users/me`; `run` — запросить отложенный диплинк, а без
 * него последний опубликованный образ. Аккаунт старше суток флаг НЕ ставит: следующей новой на
 * этом устройстве показ ещё положен.
 */
export function decideArrival(a: ArrivalInput): 'skip' | 'wait' | 'run' {
  if (a.deviceDone || a.hasPending) return 'skip';
  if (a.isNewUser) return 'run';
  if (!a.profileLoaded) return 'wait';
  return a.accountNew ? 'run' : 'skip';
}

// ─── Чужие всплывашки ждут образ из ссылки ───────────────────────────────────────────────────
//
// Новая пользовательница, пришедшая из канала, после регистрации попадает на образ из поста
// (ссылка, отложенный диплинк или запасной `latest`). Ровно в эти же секунды просыпаются хосты
// «после регистрации» — шторка приглашения, праймер уведомлений, анонс образа дня — и ложатся
// поверх образа, ради которого человек пришёл. Поэтому образ из ссылки считается занятым
// полноэкранным местом (`store/fullScreen.ts`) два отрезка подряд: пока ссылка вот-вот откроется
// и пока экран образа наверху. Хосты не отменяются, а ждут освобождения (`onFullScreenFree`).

/** Пойдёт ли этот проход повтора открывать экран: гейт открыт и есть что открыть — отложенная
 *  ссылка или положенный запасной показ. Только тогда место держится на время прохода (запрос
 *  отложенного диплинка и `latest` — сеть, до 8 с), иначе чужой показ ждать нечего. */
export function replayHoldsFullScreen(r: {
  gateOpen: boolean;
  hasPending: boolean;
  arrival: 'skip' | 'wait' | 'run';
}): boolean {
  if (!r.gateOpen) return false;
  return r.hasPending || r.arrival === 'run';
}

/** Верхний маршрут корневого стека — экран образа, открытый ссылкой. Отличаем по `publicId`:
 *  его кладёт только исполнитель диплинков, образ из пуша «Новый образ» открывается без
 *  параметров и чужих показов не держит. */
export function deepLinkLookOnTop(
  top: { name: string; params?: object | undefined } | null | undefined,
): boolean {
  if (top?.name !== 'ShopLook') return false;
  const publicId = (top.params as { publicId?: unknown } | undefined)?.publicId;
  return typeof publicId === 'string' && publicId.length > 0;
}
