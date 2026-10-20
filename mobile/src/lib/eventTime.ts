import { MONTHS_GENITIVE as MONTHS } from './format';
import { NEW_ACCENT } from './newAccent';

/** Event date/time formatting (D-49). ISO strings are UTC on the wire; Date() renders them in the
 * device's local zone, which is what the attendee needs to see. Manual RU month names — no reliance
 * on Intl locale data being present in Hermes. Названия месяцев — общие (`lib/format`): за ними
 * пришла история обращений (D-72), и второй копии списка быть не должно. */

/** Как называем событие. 2.0 — без «свопа» и без «поблизости» (запрет копии; ux-гейт: «Субботний
 *  своп» тянет за собой Даром, нейтрально — «встреча»). 1.x живёт со своими словами до выпила Даром. */
export const EVENT_WORDS = NEW_ACCENT
  ? { kicker: 'Офлайн-встреча', label: 'Офлайн-встреча', ended: 'Спасибо всем, кто пришёл. Следующая встреча скоро.' }
  : {
      kicker: 'Офлайн-своп поблизости',
      label: 'Офлайн-своп',
      ended: 'Спасибо всем, кто пришёл. Следующий своп — скоро.',
    };

function hhmm(d: Date): string {
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

const WEEKDAYS_SHORT = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];

/** Строка анонса на «Сегодня» (холст `TodayEvent`): «сб, 14:00». */
export function formatEventDayTime(startsAt: string): string {
  const s = new Date(startsAt);
  return `${WEEKDAYS_SHORT[s.getDay()]}, ${hhmm(s)}`;
}

/** Banner: «12 июля» — day + month, no time. */
export function formatEventShort(startsAt: string): string {
  const s = new Date(startsAt);
  return `${s.getDate()} ${MONTHS[s.getMonth()]}`;
}

/** Detail: «12 июля, 14:00–17:00» — start date + the full window (end time removes the «how long am
 * I committing» anxiety, ux-gate). */
export function formatEventWhen(startsAt: string, endsAt: string): string {
  const s = new Date(startsAt);
  const e = new Date(endsAt);
  return `${s.getDate()} ${MONTHS[s.getMonth()]}, ${hhmm(s)}–${hhmm(e)}`;
}
