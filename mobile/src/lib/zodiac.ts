/**
 * Знак Солнца по дню и месяцу — живая строка на шаге «Когда у тебя день рождения?» (6б,
 * `08-wave1-spec.md` §3). Границы те же, что у бэка (`assets/autopost/zodiac-profiles.json`);
 * с годом бэк считает знак по эфемеридам, и в день смены знака строка может разойтись на сутки —
 * правда сохранится серверная.
 */
export type SignKey =
  | 'aries'
  | 'taurus'
  | 'gemini'
  | 'cancer'
  | 'leo'
  | 'virgo'
  | 'libra'
  | 'scorpio'
  | 'sagittarius'
  | 'capricorn'
  | 'aquarius'
  | 'pisces';

export interface Sign {
  key: SignKey;
  name: string;
  glyph: string;
  /** [месяц, день] начала и конца включительно. */
  starts: [number, number];
  ends: [number, number];
}

export const SIGNS: readonly Sign[] = [
  { key: 'aries', name: 'Овен', glyph: '♈︎', starts: [3, 21], ends: [4, 19] },
  { key: 'taurus', name: 'Телец', glyph: '♉︎', starts: [4, 20], ends: [5, 20] },
  { key: 'gemini', name: 'Близнецы', glyph: '♊︎', starts: [5, 21], ends: [6, 20] },
  { key: 'cancer', name: 'Рак', glyph: '♋︎', starts: [6, 21], ends: [7, 22] },
  { key: 'leo', name: 'Лев', glyph: '♌︎', starts: [7, 23], ends: [8, 22] },
  { key: 'virgo', name: 'Дева', glyph: '♍︎', starts: [8, 23], ends: [9, 22] },
  { key: 'libra', name: 'Весы', glyph: '♎︎', starts: [9, 23], ends: [10, 22] },
  { key: 'scorpio', name: 'Скорпион', glyph: '♏︎', starts: [10, 23], ends: [11, 21] },
  { key: 'sagittarius', name: 'Стрелец', glyph: '♐︎', starts: [11, 22], ends: [12, 21] },
  { key: 'capricorn', name: 'Козерог', glyph: '♑︎', starts: [12, 22], ends: [1, 19] },
  { key: 'aquarius', name: 'Водолей', glyph: '♒︎', starts: [1, 20], ends: [2, 18] },
  { key: 'pisces', name: 'Рыбы', glyph: '♓︎', starts: [2, 19], ends: [3, 20] },
];

/** Глиф знака с U+FE0E (текстовое начертание): без него iOS рисует ♑ цветным эмодзи, и водяной
 *  знак тон в тон с ночной бумагой становится фиолетовой плашкой поверх текста. Глиф с сервера
 *  (`StarsCard.glyph`) селектора не несёт — берём отсюда по ключу. */
export function glyphOf(key: string | null | undefined): string {
  return SIGNS.find((s) => s.key === key)?.glyph ?? '';
}

const GENITIVE = [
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

export const MONTHS_SHORT = [
  'янв',
  'фев',
  'мар',
  'апр',
  'мая',
  'июн',
  'июл',
  'авг',
  'сен',
  'окт',
  'ноя',
  'дек',
];

function inSign(s: Sign, month: number, day: number): boolean {
  const md = month * 100 + day;
  const a = s.starts[0] * 100 + s.starts[1];
  const b = s.ends[0] * 100 + s.ends[1];
  return a <= b ? md >= a && md <= b : md >= a || md <= b;
}

export function signOf(day: number, month: number): Sign {
  return SIGNS.find((s) => inSign(s, month, day)) ?? SIGNS[0]!;
}

/** «Скорпион · с 23 октября по 21 ноября». */
export function signLine(s: Sign): string {
  return `${s.name} · с ${s.starts[1]} ${GENITIVE[s.starts[0] - 1]} по ${s.ends[1]} ${GENITIVE[s.ends[0] - 1]}`;
}

/** Дней в месяце; без года февраль — 29 (как у бэка: 29 февраля без года тоже даёт знак). */
export function daysIn(month: number, year: number | null): number {
  if (month === 2) return year == null || (year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)) ? 29 : 28;
  return [4, 6, 9, 11].includes(month) ? 30 : 31;
}
