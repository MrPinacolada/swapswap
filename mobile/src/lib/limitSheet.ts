/**
 * Шторка исчерпания (SPEC-2, шаг 6; D-192): тексты по данным `Features`, без побочных эффектов.
 *
 * Первый и главный выход — когда будет снова, второй — открыть сейчас. Дата из сервера: у примерок
 * конец 30-дневного окна (`tryon_next_at`), у образа на фото местный понедельник бесплатной
 * (`look_on_me_next_at`) или следующая неделя бюджета у Basic и Pro (`look_next_at`).
 */
import type { Features } from '../types/features';
import { MONTHS_GENITIVE } from './format';

export type LimitPart = 'tryon' | 'look';

export interface LimitCopy {
  part: LimitPart;
  title: string;
  /** Подзаголовок; `null` — без строки. */
  sub: string | null;
  /** Ссылка «Снять вещь ›»: награда недели у бесплатной ещё не взята. */
  takeItem: boolean;
  /** Второй выход есть: касса включена и есть что продать (у Pro на образе нет). */
  canOpen: boolean;
}

/** В винительном: «в понедельник», «во вторник». */
const WEEKDAYS = ['в воскресенье', 'в понедельник', 'во вторник', 'в среду', 'в четверг', 'в пятницу', 'в субботу'];
/** Ровно через неделю тот же день: «в следующий понедельник» (бесплатная потратила образ недели в
 *  понедельник и видит следующий). */
const NEXT_WEEKDAYS = [
  'в следующее воскресенье',
  'в следующий понедельник',
  'в следующий вторник',
  'в следующую среду',
  'в следующий четверг',
  'в следующую пятницу',
  'в следующую субботу',
];

/** `YYYY-MM-DD` — местный день, без сдвига зоны; остальное — момент UTC. */
function parse(iso: string): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(iso);
}

function dayStart(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** «завтра», «в понедельник» (до недели вперёд), ровно через неделю «в следующий понедельник»,
 *  дальше «3 декабря». `null` — дата не читается или уже прошла. */
export function whenWords(iso: string, now: Date = new Date()): string | null {
  const d = parse(iso);
  if (Number.isNaN(d.getTime())) return null;
  const days = Math.round((dayStart(d) - dayStart(now)) / 86_400_000);
  if (days < 1) return null;
  if (days === 1) return 'завтра';
  if (days < 7) return WEEKDAYS[d.getDay()]!;
  if (days === 7) return NEXT_WEEKDAYS[d.getDay()]!;
  return `${d.getDate()} ${MONTHS_GENITIVE[d.getMonth()]}`;
}

export interface LimitContext {
  /** Примерка вещи, которой ещё нет в сохранённом: просим отметить сердцем. */
  unsavedItem?: boolean;
}

/** Тексты шторки или `null`: даты нет — шторку не показываем, остаётся прежний экран доступа. */
export function limitCopy(
  part: LimitPart,
  f: Features | null,
  ctx: LimitContext = {},
  now: Date = new Date(),
): LimitCopy | null {
  if (!f) return null;
  const free = f.plan === 'free';
  const iso = part === 'tryon' ? (free ? f.tryon_next_at : null) : free ? f.look_on_me_next_at : f.look_next_at;
  // Своя дата важнее паузы: свой лимит выбран — «завтра у всех» было бы неправдой (tester 17.11).
  if (free && f.free_paused && !iso) {
    // Суточный предохранитель (SPEC-2, шаг 8): у всех бесплатных до полуночи по Москве.
    return {
      part,
      title:
        part === 'tryon'
          ? 'На сегодня примерки закончились у\u00a0всех'
          : 'На сегодня образы на тебе закончились у\u00a0всех',
      sub: 'Завтра снова будут.',
      takeItem: false,
      canOpen: f.access_on,
    };
  }
  const when = iso ? whenWords(iso, now) : null;
  if (!when) return null;
  const canOpen = f.access_on && !(part === 'look' && f.plan === 'pro');
  // Предлог не висит в конце строки заголовка: «в понедельник» переносится целиком.
  const at = when.replace(/^(во?) /, '$1\u00a0');
  if (part === 'tryon') {
    return {
      part,
      title: `Примерки снова будут ${at}`,
      sub: ctx.unsavedItem ? 'Сохрани вещь сердцем, чтобы примерить её тогда.' : null,
      takeItem: false,
      canOpen,
    };
  }
  const takeItem = free && f.look_bonus_open === true;
  return {
    part,
    title: free ? `Новый образ на тебе ${at}` : `Новые образы на тебе будут ${at}`,
    sub: takeItem ? 'А раньше, если снимешь свою вещь: примерю образ с ней уже на этой неделе.' : null,
    takeItem,
    canOpen,
  };
}
