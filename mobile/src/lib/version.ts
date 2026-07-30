/**
 * Сравнение версий приложения. Отдельный модуль без импортов RN/Expo — чтобы логику можно
 * было покрыть тестами (jest в проекте настроен на чистый TS) и чтобы она не зависела от
 * платформы: ошибка здесь стоит либо «человек навсегда отрезан от обновлений», либо
 * «баннер врёт на свежей сборке».
 */

/** Числовое сравнение по частям: "0.1.10" новее "0.1.9", хотя строкой — наоборот. */
export function isNewer(latest: string, current: string): boolean {
  const parse = (v: string): number[] =>
    v
      .trim()
      .split('.')
      .map((p) => Number.parseInt(p, 10))
      .map((n) => (Number.isFinite(n) ? n : 0));
  const a = parse(latest);
  const b = parse(current);
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i += 1) {
    const l = a[i] ?? 0;
    const c = b[i] ?? 0;
    if (l !== c) return l > c;
  }
  return false;
}
