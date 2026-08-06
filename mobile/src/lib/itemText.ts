/** UX-gate copy + chip styling for item states (docs/ux/sprint-2-give-feed.md §1–§5). */
import { color } from '../theme';
import type { ItemCondition, ItemStatus } from '../types/item';

export const conditionLabel: Record<ItemCondition, string> = {
  NEW: 'новое',
  LIKE_NEW: 'почти новое',
  GOOD: 'хорошее',
  FAIR: 'с историей',
};

/** D-52: a compact size badge for a card, derived from the namespaced code (no catalog lookup):
 * APPAREL_44/SHOE_40/KIDS_S_22 → «р. 44»; KIDS_H_92 → «92 см» (height, self-describing). */
export function sizeBadge(code: string): string {
  const num = code.split('_').pop() ?? code;
  return code.startsWith('KIDS_H_') ? `${num} см` : `р. ${num}`;
}

/** B-05: the upload-screen condition picker — title + always-visible criterion (UX-1). */
export const conditionOptions: readonly { value: ItemCondition; title: string; hint: string }[] = [
  { value: 'NEW', title: 'Новое', hint: 'Не надевали, с бирками или без' },
  { value: 'LIKE_NEW', title: 'Почти новое', hint: 'Надевали пару раз, без следов носки' },
  { value: 'GOOD', title: 'Хорошее', hint: 'Носили аккуратно, дефектов нет' },
  { value: 'FAIR', title: 'С историей', hint: 'Есть лёгкие следы: катышки, потёртости, выцветание' },
];

/** B-05: neuro defect tags → receiver-facing labels (factual, no judgement). */
export const defectLabel: Record<string, string> = {
  stain: 'есть пятно',
  pilling: 'катышки',
  tear: 'есть дырка',
  zipper_button: 'молния / пуговицы',
  stretched: 'растянуто',
  pet_smell: 'след питомца',
  discoloration: 'выцвело',
  // D-83: теги детской ветки модерации (игрушки и книги) — у одежды их не бывает.
  missing_parts: 'комплект неполный',
  broken: 'сломано',
  marked_up: 'есть пометки',
};

/**
 * Подписи дефектов для карточки. Незнакомый тег МОЛЧА выпадает.
 *
 * Раньше здесь был `defectLabel[f] ?? f`, и неизвестный тег печатался сырым ключом — то есть
 * при первом же расширении словаря на бэке получательница увидела бы на карточке «missing_parts»
 * латиницей. Бэк — источник правды по вокабуляру, но он ездит НЕЗАВИСИМО от мобилки (магазина
 * нет, обновления идут OTA), поэтому клиент обязан переживать тег, о котором ещё не слышал.
 */
export function defectChips(flags: string[]): string[] {
  return flags.map((f) => defectLabel[f]).filter((label): label is string => label != null);
}

export interface ChipStyle {
  label: string;
  bg: string;
  fg: string;
}

export function statusChip(status: ItemStatus): ChipStyle {
  switch (status) {
    case 'PENDING':
      return { label: 'Проверяем', bg: color.surfaceSunk, fg: color.muted };
    case 'NEEDS_REVIEW':
      // Low-signal, NOT a warning: a human is just taking a closer look (surface-sunk + muted).
      return { label: 'На проверке', bg: color.surfaceSunk, fg: color.muted };
    case 'ACTIVE':
      return { label: 'Активна', bg: color.giveTint, fg: color.giveDeep };
    case 'PENDING_ACCEPTANCE':
      // D-18: a receiver requested it — the owner needs to accept. Accent (the «беру» side).
      return { label: 'Хотят забрать', bg: color.accentTint, fg: color.accentDeep };
    case 'RESERVED':
      return { label: 'Зарезервирована', bg: color.surfaceSunk, fg: color.ink };
    case 'HANDED_OVER':
      return { label: 'Отдана', bg: color.surfaceSunk, fg: color.muted };
    case 'CHARITY_PENDING':
      // D-51 §6: owner earmarked it for charity. State label, not a claim of completed transfer.
      return { label: 'В благотворительность', bg: color.giveTint, fg: color.giveDeep };
    case 'REJECTED':
      return { label: 'Не прошла проверку', bg: color.surfaceSunk, fg: color.ink };
    default:
      // Defensive: never crash the card on a future/unknown backend status (contract drift).
      return { label: '—', bg: color.surfaceSunk, fg: color.muted };
  }
}

/** Points-reveal copy — ties points to condition, give-language (never "стоимость"). */
export function pointsRevealCopy(condition: ItemCondition, points: number): string {
  switch (condition) {
    case 'NEW':
      return `Вещь новая, поэтому +${points} баллов. Их ты получишь, как только вещь заберут.`;
    case 'LIKE_NEW':
      return `Вещь почти новая, поэтому +${points} баллов. Их ты получишь, когда вещь заберут.`;
    case 'GOOD':
      return `Вещь в хорошем состоянии, поэтому +${points} баллов. Их ты получишь, когда вещь заберут.`;
    case 'FAIR':
      return `Вещь с историей, поэтому +${points} баллов. Всё равно отдашь с пользой.`;
  }
}

/** Leading clause for the celebratory "+N" reveal block (number rendered separately, big). */
export const revealLead: Record<ItemCondition, string> = {
  NEW: 'Новая — получишь, когда вещь заберут',
  LIKE_NEW: 'Почти новая — получишь, когда вещь заберут',
  GOOD: 'В хорошем состоянии — получишь, когда вещь заберут',
  FAIR: 'С историей — получишь, когда вещь заберут',
};

export const distanceLabel: Record<'own' | 'neighbor', string> = {
  own: 'твой город',
  neighbor: 'рядом',
};
