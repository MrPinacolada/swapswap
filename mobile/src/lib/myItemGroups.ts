import type { Item } from '../types/item';

/** Раскладка экрана «Мои вещи» (owner 2026-08-03: «все в кучу — отданное, не пройденное
 *  модерацией и все такое»).
 *
 *  Два сегмента, а не восемь табов по числу статусов. Причина — то же решение, что и на
 *  «Сделках»: вложенные табы при 0–5 записях дают пустые экраны, которые читаются как поломка.
 *  Вместо этого внутри сегмента заголовки-группы, пустые не рендерятся, при одной группе
 *  заголовков нет вовсе.
 *
 *  «История» — намеренно НЕ «Отданные»: туда же падает CHARITY_PENDING, где физической передачи
 *  ещё не было, и называть это «отдано» нельзя (D-51). */
export type MyItemsTab = 'work' | 'history';

export interface MyItemGroup {
  title: string;
  rows: Item[];
}

/** Ждёт ли вещь действия ИМЕННО владельца. Это единственная группа, которую нельзя прятать:
 *  непочиненная вещь — минус вещь в ленте, а попыток на исправление конечное число. */
export function needsOwnerAction(item: Item): boolean {
  // Только отклонённые с оставшимися попытками. Предложение off-ramp (D-51 §6) ретайрнуто
  // целиком 2026-08-03 — ни карточки, ни флага, ни воркера больше нет.
  return item.status === 'REJECTED' && (item.resubmits_left ?? 0) > 0;
}

const HISTORY: ReadonlySet<Item['status']> = new Set(['HANDED_OVER', 'CHARITY_PENDING']);

export function isHistoryItem(item: Item): boolean {
  return HISTORY.has(item.status);
}

/** Группы внутри выбранного сегмента. Порядок групп — по убыванию срочности для владельца;
 *  порядок ВНУТРИ группы не трогаем (бэк отдаёт новые сверху). */
export function groupMyItems(items: Item[], tab: MyItemsTab): MyItemGroup[] {
  if (tab === 'history') {
    const rows = items.filter(isHistoryItem);
    return rows.length ? [{ title: 'История', rows }] : [];
  }
  const live = items.filter((i) => !isHistoryItem(i));
  const groups: MyItemGroup[] = [
    { title: 'Нужен твой ответ', rows: live.filter(needsOwnerAction) },
    // «Проверяем» подняли со ЧЕТВЁРТОГО места на второе (owner 2026-08-21). Порядок задавался
    // «по убыванию срочности», и по этой мерке вещь на модерации несрочная — делать с ней
    // нечего. Но на этот экран попадают СРАЗУ ПОСЛЕ загрузки, и тогда единственное, что человек
    // ищет, — только что отданная вещь. Внизу списка её не видно без прокрутки, и это читается
    // как «не загрузилось». Выше остаётся только «Нужен твой ответ»: там конечное число попыток
    // на исправление, её уступать нельзя.
    {
      title: 'Проверяем',
      rows: live.filter((i) => i.status === 'PENDING' || i.status === 'NEEDS_REVIEW'),
    },
    {
      title: 'В сделке',
      rows: live.filter(
        (i) => i.status === 'PENDING_ACCEPTANCE' || i.status === 'RESERVED',
      ),
    },
    {
      title: 'В ленте',
      rows: live.filter((i) => i.status === 'ACTIVE' && !needsOwnerAction(i)),
    },
    // Отклонённая вещь без попыток — отдельная группа, а не хвост «нужен ответ»: действие там
    // другое (залить заново отдельной вещью), и мешать их значит обещать починку, которой нет.
    {
      title: 'Не получилось',
      rows: live.filter((i) => i.status === 'REJECTED' && !needsOwnerAction(i)),
    },
  ];
  return groups.filter((g) => g.rows.length > 0);
}

/** Счётчик для бейджа на сегменте «В работе». Считаем ТОЛЬКО то, что ждёт владельца: бейдж на
 *  всём подряд превратился бы в постоянную красную точку и перестал что-либо значить. */
export function ownerActionCount(items: Item[]): number {
  return items.filter((i) => !isHistoryItem(i) && needsOwnerAction(i)).length;
}
