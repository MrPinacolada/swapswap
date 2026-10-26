/**
 * Коллаж мудборда (волна 5, `21-wave5-spec.md`): общий вход в сборку, ключ повтора и тексты.
 *
 * Сборку начинают пять мест: «Собрать мудборд» в конце анкеты, «Нарисовать иначе» и «Пересобрать
 * с учётом» на M11, «Пересобрать» в «Уточнить» и «Нарисовать заново?» над устаревшим коллажем.
 * Все идут через `openCollage`: живая сборка — смотреть её, решения про фото ещё нет — сначала
 * M10⁰, иначе — M10 с новым ключом повтора. Коллаж выключен на сервере — `'off'`, вызывающий
 * остаётся на досках волны 3.
 */
import { ApiClientError } from '../api/client';
import { getCollage } from '../api/style';
import type { CollageReason, CollageTrigger, StyleCollage, StyleCollageState } from '../types/style';
import { pluralRu } from './format';

/** Ключ повтора: тот же — та же сборка (сервер отвечает 200, второй генерации нет). */
export function newReqId(): string {
  const rnd = Math.random().toString(36).slice(2, 12);
  return `${Date.now().toString(36)}-${rnd}`;
}

/** 404 на ручках коллажа — флаг `MOOD_COLLAGE_ENABLED` выключен. */
export function isCollageOff(e: unknown): boolean {
  return e instanceof ApiClientError && e.status === 404;
}

export function isLive(c: StyleCollage | null | undefined): c is StyleCollage {
  return c != null && (c.status === 'queued' || c.status === 'building');
}

export type CollageGo =
  | { route: 'MoodBuild'; params: { buildId: number } | { trigger: CollageTrigger; reason: CollageReason | null; reqId: string } }
  | { route: 'MoodConsent'; params: { trigger: CollageTrigger; reason: CollageReason | null } };


/** Куда вести по нажатию «нарисовать». Чистая функция над состоянием — под тестом. */
export function collageRoute(
  st: StyleCollageState,
  trigger: CollageTrigger,
  reason: CollageReason | null = null,
  reqId: string = newReqId(),
): CollageGo {
  if (isLive(st.collage)) return { route: 'MoodBuild', params: { buildId: st.collage.build_id } };
  if (st.face_consent == null) return { route: 'MoodConsent', params: { trigger, reason } };
  return { route: 'MoodBuild', params: { trigger, reason, reqId } };
}

/**
 * Начать сборку. `go` получает маршрут и ведёт `navigate` или `replace` (из анкеты — `replace`,
 * чтобы «назад» не возвращал в вопросы). → `'off'`, если коллаж выключен; ошибку сети пробрасывает.
 */
export async function openCollage(
  go: (next: CollageGo) => void,
  trigger: CollageTrigger,
  reason: CollageReason | null = null,
): Promise<'started' | 'off'> {
  let st: StyleCollageState;
  try {
    st = await getCollage();
  } catch (e) {
    if (isCollageOff(e)) return 'off';
    throw e;
  }
  go(collageRoute(st, trigger, reason));
  return 'started';
}

const MONTHS = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
];

/** «14 января» — дата следующего окна пересборок по её часам. `null` — даты нет. */
export function nextDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

/** Строка под «Нарисовать иначе» и над «Пересобрать»: сколько осталось или когда следующая. */
export function rebuildsLine(left: number | null | undefined, nextAt: string | null | undefined): string | null {
  if (left == null) return null;
  if (left > 0) return `Осталось ${left} ${pluralRu(left, 'пересборка', 'пересборки', 'пересборок')}`;
  const when = nextDate(nextAt);
  return when ? `Следующая пересборка ${when}` : 'Пересборки на этот период закончились';
}

/** Почему коллаж нарисован без её фото, хотя согласие было (2.5). */
export function faceSkipText(skip: string | null | undefined): string | null {
  switch (skip) {
    case null:
    case undefined:
      return null;
    case 'child':
      return 'Нарисовала без твоего фото: на снимке ребёнок.';
    case 'many':
      return 'Нарисовала без твоего фото: на снимке не только ты.';
    case 'face':
      return 'Нарисовала без твоего фото: на снимке не видно лица.';
    case 'no_photo':
      return 'Нарисовала без твоего фото: своего фото пока нет.';
    default:
      return 'Нарисовала без твоего фото: не получилось проверить снимок.';
  }
}

/** M12 и M12″: заголовок и текст по коду ошибки сборки. */
export function failureCopy(error: string | null | undefined): { title: string; body: string; retry: boolean } {
  if (error === 'unavailable' || error === 'mood_unavailable') {
    return {
      title: 'Сборка сейчас недоступна',
      body: 'Попробуй через пару часов. Ответы сохранены.',
      retry: false,
    };
  }
  return { title: 'Не собрался', body: 'Ответы сохранены, ничего заново отвечать не нужно.', retry: true };
}
