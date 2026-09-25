/**
 * Русское склонение при числительном: `pluralRu(3, 'день', 'дня', 'дней')` → «дня». Общий
 * хелпер для мест, где слово меняется, а не только число (`pointsLabel`/`dealsLabel` держат свои
 * словари по-прежнему: у них слово одно и в подписи, и в ленте).
 */
export function pluralRu(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  if (abs >= 11 && abs <= 14) return many;
  if (last === 1) return one;
  if (last >= 2 && last <= 4) return few;
  return many;
}

/** RU plural for points: 1 балл · 2 балла · 5 баллов. */
export function pointsLabel(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  let word = 'баллов';
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'балл';
    else if (last >= 2 && last <= 4) word = 'балла';
  }
  return `${n} ${word}`;
}

/** Цена товара SWAP Shop: `7999` → «7 999 ₽». Разряды через узкий неразрывный пробел, перед
 *  знаком рубля — обычный неразрывный: пилюля цены не переносится ни по разрядам, ни перед «₽».
 *  Только финальная цена (D-0.25), зачёркнутой форматтера нет намеренно. */
export function rubLabel(n: number): string {
  const whole = Math.round(Math.abs(n));
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return `${n < 0 ? '−' : ''}${grouped} ₽`;
}

/** Signed points for ledger rows: +9 / −7. */
export function signedPoints(n: number): string {
  return n > 0 ? `+${n}` : `${n}`.replace('-', '−');
}

/** RU plural for deals: 1 сделка · 2 сделки · 5 сделок. Used in the «★ 4.8 · N сделок» trust line. */
export function dealsLabel(n: number): string {
  const abs = Math.abs(n) % 100;
  const last = abs % 10;
  let word = 'сделок';
  if (abs < 11 || abs > 14) {
    if (last === 1) word = 'сделка';
    else if (last >= 2 && last <= 4) word = 'сделки';
  }
  return `${n} ${word}`;
}

/** Compact reputation line for a trust profile (D-13/D-40). Below the D-13 floor (< 3 completed
 * deals) the numeric rating isn't meaningful and reads as a low score → show the neutral «Новый
 * участник» instead of «★ 4.0» (ux-gate: don't stigmatise newcomers). Used in the accept-card,
 * the deal header and the partner sheet so cold-start is framed identically everywhere. */
export function trustLine(rating: number, dealCount: number): string {
  if (dealCount < 3) return 'Новый участник';
  return `★ ${rating.toFixed(1)} · ${dealsLabel(dealCount)}`;
}

/**
 * Названия месяцев в родительном падеже («12 августа»). Живут здесь, а не в `lib/eventTime`:
 * за ними пришёл второй экран (история обращений, D-72), и второй копии массива быть не должно.
 * Ручной список, без Intl: на locale-данные в Hermes не полагаемся.
 */
export const MONTHS_GENITIVE = [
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
] as const;

/**
 * Дата события в жизни человека: «12 августа», а прошлогоднее — «12 августа 2025».
 *
 * Год дописывается только когда он не текущий: в истории обращений большинство строк — этого
 * года, и «2026» в каждой из них был бы шумом; а вот прошлогоднее обращение без года читается
 * как позавчерашнее. `now` параметром — чтобы правило было проверяемым, а не зависело от часов.
 *
 * ISO с бэка — UTC; `Date` рендерит его в зоне устройства, и это ровно то, что человек ожидает
 * увидеть («когда Я это отправила»).
 */
export function formatDayMonth(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const base = `${d.getDate()} ${MONTHS_GENITIVE[d.getMonth()]}`;
  return d.getFullYear() === now.getFullYear() ? base : `${base} ${d.getFullYear()}`;
}
