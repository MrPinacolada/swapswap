/**
 * Погода для показа человеку (§3.3).
 *
 * Провайдер отдаёт `condition` сырым английским кодом OpenWeather — `clear`, `clouds`, `rain`,
 * `snow`, `drizzle`, `thunderstorm`, `mist`… Русского словаря не было ни на бэке, ни здесь, и без
 * него в интерфейсе появилось бы слово «clouds» посреди русского текста. Для человека, который
 * открыл приложение утром собраться, это не мелочь стиля: это первое впечатление, решающее,
 * откроет ли она ленту завтра (гейт UX 2026-08-25).
 */

/** Полный набор групп OpenWeather (`weather[0].main`), приведённый к нижнему регистру. */
const CONDITION_RU: Record<string, string> = {
  clear: 'ясно',
  clouds: 'облачно',
  rain: 'дождь',
  drizzle: 'морось',
  snow: 'снег',
  thunderstorm: 'гроза',
  mist: 'туман',
  fog: 'туман',
  haze: 'дымка',
  smoke: 'дым',
  dust: 'пыль',
  sand: 'песчаная взвесь',
  ash: 'вулканический пепел',
  squall: 'шквал',
  tornado: 'смерч',
};

/**
 * Состояние погоды по-русски. Незнакомый код — пустая строка, а НЕ сам код: провайдер вправе
 * завести новую группу, и в этот день человек не должен увидеть английское слово. Пустую строку
 * вызывающий просто не печатает — температуры одной достаточно.
 */
export function conditionLabel(condition: string | null | undefined): string {
  return CONDITION_RU[(condition ?? '').toLowerCase()] ?? '';
}

/**
 * Строка погоды под заголовком: «+18° · ясно».
 *
 * Печатается ОЩУЩАЕМАЯ температура, а не показания термометра, и это не косметика. Подбор
 * считается по ощущаемой (`weather_score.conditions_from`), и напечатать рядом другое число
 * значило бы объяснять решение величиной, которая его не принимала: «на экране +18, а мне суют
 * куртку» в ветреный день — то же семейство недоверия, что кардиган при +30, только с другого
 * конца (гейт UX 2026-08-25).
 */
export function weatherLine(feelsLikeC: number, condition: string | null | undefined): string {
  const deg = Math.round(feelsLikeC);
  const sign = deg > 0 ? '+' : ''; // минус несёт сам знак числа, ноль остаётся «0°»
  const label = conditionLabel(condition);
  return label ? `${sign}${deg}° · ${label}` : `${sign}${deg}°`;
}

/**
 * Подпись полосы уместности образа: «+4…+20», «от +4», «до +20».
 *
 * Полоса приходит с сервера уже отфильтрованной: неограниченная не приходит вовсе, потому что
 * «для любой погоды» — это шум, а не информация. Здесь остаётся только записать её словами.
 */
export function bandLabel(band: { min_c: number | null; max_c: number | null }): string {
  const deg = (v: number) => `${v > 0 ? '+' : ''}${Math.round(v)}°`;
  if (band.min_c != null && band.max_c != null) return `${deg(band.min_c)}…${deg(band.max_c)}`;
  if (band.min_c != null) return `от ${deg(band.min_c)}`;
  if (band.max_c != null) return `до ${deg(band.max_c)}`;
  return '';
}
