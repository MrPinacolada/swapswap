import type { Deal } from '../types/deal';
import { dealRole, isTerminalDeal } from './deal';

/** Строка списка сделок: сама сделка или сентинел-заголовок группы (приём B-37). */
export type DealListRow = Deal | { header: string; kids?: boolean };

/** Ключ строки для FlatList: у заголовка своё пространство имён, чтобы не столкнуться с id. */
export function dealRowKey(row: DealListRow): string {
  return 'header' in row ? `h:${row.header}` : String(row.id);
}

/**
 * Группировка сделок для списка «Отдаю / Забираю / SWAP Kids / Завершённые».
 *
 * Чистая функция, вынесенная из экрана «Избранное» (примерка favorites-2026-09-15 §4в): её читают
 * и прежняя вкладка «Сделки», и стек-экран «Свопы», и оба обязаны делить сделки одинаково.
 * Поведение прежнего `useMemo` сохранено байт в байт, ниже его обоснование.
 *
 * Владелец 2026-08-03: «в табе сделок свалены все сделки подряд… делить надо по Забираю и
 * Отдаю». Решение владельца против рекомендации ux-гейта (тот предлагал резать по срочности —
 * «Твой ход» / «Пока ждём»): роль — то, как владелец сам держит эти сделки в голове. Срочность
 * при этом не теряется, её несут чипы в строке («Хотят забрать» + отсчёт, «Подтверди получение»).
 *
 * «Отдаю» первой: отдача — ядро продукта и она двигает главную метрику (вещь у нового хозяина
 * за 72 ч). Завершённые остаются ОТДЕЛЬНОЙ секцией, а не разъезжаются по ролям: истории
 * десятки строк, и раскиданная по двум группам она утопила бы живые сделки под своими хвостами.
 *
 * Осознанно НЕ SectionList: расширяем уже работавший приём с сентинелом (B-37): было 2 бакета,
 * стало 3, теперь 4.
 *
 * D-83 §5.3: детские сделки идут ОДНОЙ своей секцией, а не удваивают «Отдаю»/«Забираю» по
 * слоям — 2×2 живых заголовка над четырьмя строками читаются как таблица, а не как список.
 * Роль внутри детской секции несёт пилюля в строке (тот же приём, что в «Завершённых»).
 *
 * ГРУППИРОВКА, А НЕ ФИЛЬТРАЦИЯ — это условие, а не стилистика. Сделка вне текущего слоя всё
 * равно тикает: AGREED без движения 72 ч гасится воркером, и получатель ловит −0.05 рейтинга
 * (D-22). Спрятать сделку = выписать человеку штраф за бездействие, которого он не совершал.
 */
export function groupDeals(
  deals: Deal[] | null,
  userId: number | null,
): { dealRows: DealListRow[]; showRoleIn: (d: Deal) => boolean } {
  const all = deals ?? [];
  const live = all.filter((d) => !isTerminalDeal(d.status));
  const isKids = (d: Deal) => d.item_group_key === 'KIDS';
  // namesRole — называет ли заголовок роль сам. Где называет, пилюля в строке была бы
  // повтором и съела бы ширину у названия вещи.
  const groups = [
    {
      title: 'Отдаю',
      namesRole: true,
      rows: live.filter((d) => !isKids(d) && dealRole(d, userId) === 'giver'),
    },
    {
      title: 'Забираю',
      namesRole: true,
      rows: live.filter((d) => !isKids(d) && dealRole(d, userId) === 'receiver'),
    },
    { title: 'SWAP Kids', kids: true, namesRole: false, rows: live.filter(isKids) },
    { title: 'Завершённые', namesRole: false, rows: all.filter((d) => isTerminalDeal(d.status)) },
  ].filter((g) => g.rows.length > 0);
  // Заголовок — разделитель, а не украшение: пока группа одна, делить нечего и подписывать
  // нечего. Пустые группы не рендерятся — без заглушек вида «здесь пока пусто».
  const headed = groups.length >= 2;
  const roleIds = new Set(
    groups.filter((g) => !headed || !g.namesRole).flatMap((g) => g.rows.map((d) => d.id)),
  );
  return {
    dealRows: headed
      ? groups.flatMap<DealListRow>((g) => [{ header: g.title, kids: g.kids }, ...g.rows])
      : ((groups[0]?.rows ?? []) as DealListRow[]),
    showRoleIn: (d: Deal) => roleIds.has(d.id),
  };
}
