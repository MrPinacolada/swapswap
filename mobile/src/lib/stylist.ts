/**
 * Нить (волна 4, `18-wave4-spec.md` шаг 6): чистые правила экрана — без React, сети и стора,
 * поэтому покрыты тестами целиком.
 */
import type { RootStackParamList } from '../navigation/types';
import { formatDayMonth } from './format';
import type { LookItem, LookSlot, WardrobeItem } from '../types/wardrobe';
import type {
  StylistChip,
  StylistFailure,
  StylistLook,
  StylistMehReason,
  StylistMessage,
  StylistReportReason,
  StylistStep,
} from '../types/stylist';

/** Сообщения по возрастанию id; пришедшее заменяет своё по id (ответ мог прийти и по сокету, и
 *  догрузкой). */
export function mergeMessages(cur: StylistMessage[], incoming: StylistMessage[]): StylistMessage[] {
  if (!incoming.length) return cur;
  const byId = new Map(cur.map((m) => [m.id, m] as const));
  for (const m of incoming) byId.set(m.id, m);
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** Последний готовый ответ Нити — для розы на «Стиле» и для догрузки. */
export function lastAnswer(messages: StylistMessage[]): StylistMessage | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i]!;
    if (m.author === 'nit' && m.status === 'done') return m;
  }
  return null;
}

/** Непрочитанный ответ: есть готовый ответ новее последнего увиденного (точка на розе, 6.4). */
export function hasUnread(messages: StylistMessage[], lastSeenId: number): boolean {
  const last = lastAnswer(messages);
  return last != null && last.id > lastSeenId;
}

/** Ответ ещё в работе (один в работе — 1.3): поле ввода ждёт, скелет образов на месте ответа. */
export function pendingAnswer(messages: StylistMessage[]): StylistMessage | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i]!;
    if (m.author === 'nit' && (m.status === 'queued' || m.status === 'answering')) return m;
  }
  return null;
}

/** Служебные приставки ответа (`stylist/texts.py`: BODY_PREFIX, SAVED_PREFIX) — не реплика по
 *  сути, роза их не цитирует. */
const PREFIXES = ['Про фигуру не советую.', 'Своих вещей пока не вижу, собираю из сохранённого и магазинов.'];

/** Последняя реплика Нити одной строкой для розы: первый пузырь по сути, без переносов. */
export function roseQuote(messages: StylistMessage[]): string | null {
  const parts = bubbles(lastAnswer(messages)?.text ?? null)
    .map((t) => t.replace(/\s+/g, ' '))
    .map((t) => PREFIXES.reduce((acc, p) => (acc.startsWith(p) ? acc.slice(p.length).trim() : acc), t))
    .filter(Boolean);
  return parts[0] ? `«${parts[0]}»` : null;
}

/** Реплики ответа: сервер склеивает пузыри пустой строкой, не больше трёх (6.2). */
export function bubbles(text: string | null): string[] {
  if (!text) return [];
  return text
    .split(/\n\s*\n/)
    .map((t) => t.trim())
    .filter(Boolean)
    .slice(0, 3);
}

export const STEP_TEXT: Record<StylistStep, string> = {
  look_photo: 'Смотрю фото',
  look_wardrobe: 'Смотрю Шкаф',
  build_looks: 'Собираю образы',
  pick_shop: 'Подбираю в магазинах',
};

/** 12а: «Дольше обычного» через 20 с, сдаёмся на 60-й (свип сервера — 90 с). */
export const LONG_WAIT_MS = 20_000;
export const GIVE_UP_MS = 60_000;

export const FAILURE_TEXT: Record<StylistFailure, string> = {
  consent: 'Нужно разрешение на сервисы за рубежом.',
  timeout: 'Не получилось ответить.',
  provider: 'Не получилось ответить.',
  unavailable: 'Нить сейчас недоступна. Попробуй чуть позже.',
};

/** Причины «Не очень» на образе Нити (12б′, пятая — владелец 21.10). Порядок — как на холсте v95. */
export const MEH_REASONS: readonly { key: StylistMehReason; label: string }[] = [
  { key: 'not_my_style', label: 'Не мой стиль' },
  { key: 'not_weather', label: 'Не по погоде' },
  { key: 'too_bold', label: 'Слишком смело' },
  { key: 'too_much_shop', label: 'Много вещей из магазинов' },
  { key: 'other', label: 'Другой вариант' },
];

/** Жалоба на ответ (12м″, `18-wave4-spec.md` 5.2). */
export const REPORT_REASONS: readonly {
  key: StylistReportReason;
  label: string;
}[] = [
  { key: 'body_health', label: 'Про фигуру, вес или здоровье' },
  { key: 'offensive', label: 'Обидно или грубо' },
  { key: 'wrong', label: 'Неправда или не по вопросу' },
  { key: 'ads', label: 'Слишком навязывает покупки' },
  { key: 'other', label: 'Другое' },
];
export const REPORT_COMMENT_MAX = 300;

/** Винительный для слов категорий: меняется только женский род на -а/-я («юбку», «куртку»);
 *  пальто, жилет, джинсы совпадают с именительным. Зеркало `thread._accusative` на бэке. */
export function accusative(word: string): string {
  // Меняется первое слово: «юбка миди» → «юбку миди».
  const [head = '', ...rest] = word.split(' ');
  const acc = head.endsWith('а') ? `${head.slice(0, -1)}у` : head.endsWith('я') ? `${head.slice(0, -1)}ю` : head;
  return [acc, ...rest].join(' ');
}

/** Подпись чипа: «Добавить вещь в Шкаф» называет вещь с фото («Добавить юбку в Шкаф», 12в). */
export function chipLabel(chip: StylistChip, answer: StylistMessage): string {
  if (chip.id !== 'add_photo_item') return chip.label;
  const word = answer.looks.flatMap((l) => l.members).find((m) => m.role === 'photo')?.word;
  return word ? `Добавить ${accusative(word)} в Шкаф` : chip.label;
}

/** Пути из 12д («Нужно хоть что-то одно»): под ответом карточками с подписью, а не чипами в строке. */
export const PATH_CHIPS: Record<string, { sub: string; icon: 'sparkles-outline' | 'camera-outline' | 'bag-handle-outline' }> = {
  build_mood: { sub: 'Пара минут, и пойму, что тебе близко', icon: 'sparkles-outline' },
  shoot_item: { sub: 'Одной уже хватит для первого образа', icon: 'camera-outline' },
  browse_shops: { sub: 'Сохрани то, что понравится, и соберу из этого', icon: 'bag-handle-outline' },
};

/** Чипы-переходы на клиенте (12д, 12в): у них нет вопроса к Нити. */
export const ROUTE_CHIPS = new Set(['shoot_item', 'build_mood', 'browse_shops', 'add_photo_item', 'pick_item']);

/** Сколько часов до нового суточного счёта Нити; строка состояния лимита (SPEC-0-1, 2.4). */
export function limitTitle(resetAt: string | null, now: number): string {
  const left = resetAt ? new Date(resetAt).getTime() - now : NaN;
  if (left > 0 && left < 6 * 3_600_000) {
    const h = Math.max(1, Math.ceil(left / 3_600_000));
    return `Нить снова ответит через ${h} ч`;
  }
  return 'Нить снова ответит завтра';
}

/** Уточнения под ответом (2.7): собирает код по прошлому ответу, контекст им не нужен — сервер
 *  отвечает 422 на уточнение с контекстом (tester, 22.10). Зеркало `chips.Kind.REFINE`. */
export const REFINE_CHIPS = new Set([
  'more',
  'simpler',
  'dressier',
  'warmer',
  'own_only',
  'what_missing',
  'base_from_shops',
  'everyday',
  'office',
  'date',
  'party',
]);

const SLOTS = new Set<LookSlot>(['TOP', 'BOTTOM', 'DRESS', 'OUTERWEAR', 'FOOTWEAR', 'BAG', 'ACCESSORY']);

/**
 * Образ Нити → вещи сцены `LookStage` (раскладка как на полке). Сцене нужны только id, картинка и
 * место; остальное — нейтральные значения временной вещи. Вещь с фото вопроса на раскладку не
 * ложится: у неё нет вырезки, она стоит миниатюрой кадра в углу плитки (холст v95, 12в).
 */
export function stageItems(look: StylistLook): LookItem[] {
  return look.members
    .filter((m) => m.role !== 'photo' && m.image != null && SLOTS.has(m.slot as LookSlot))
    .map((m, i) => ({
      slot: m.slot as LookSlot,
      layout: null,
      item: {
        // Вещь Шкафа — свой id, товар — отрицательный: ключи слоёв сцены не сталкиваются.
        id: m.wardrobe_item_id ?? -(m.product_id ?? i + 1),
        source_type: m.role === 'own' ? 'OWN' : 'SHOP_PRODUCT',
        title: m.word,
        group_key: null,
        custom_category_id: null,
        warmth: null,
        bg_status: 'DONE',
        display_mode: 'AUTO',
        has_cutout: true,
        photo: m.image!,
      } as WardrobeItem,
    }));
}

/** Плитки образа с вещью магазина: знак сумки, как на полке (11л). */
export function hasShop(look: StylistLook): boolean {
  return look.members.some((m) => m.role === 'fill' || m.role === 'complement' || m.role === 'saved');
}

/** Вопрос, на который отвечает сообщение (картинка вещи с фото — `photo_url` вопроса, шаг 4). */
export function questionOf(messages: StylistMessage[], answer: StylistMessage): StylistMessage | null {
  return answer.reply_to != null ? (messages.find((m) => m.id === answer.reply_to) ?? null) : null;
}

/** «18:40» — время пузыря в зоне устройства. */
export function timeLabel(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function dayKey(d: Date): string {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

/** Разделитель дня в переписке (12о): «Сегодня» или «8 октября». */
export function dayLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return dayKey(d) === dayKey(now) ? 'Сегодня' : formatDayMonth(iso, now);
}

/** Вход в Нить из карточки своей вещи: `show` (кнопка Д7) сразу просит образы с ней. */
export function askItemParams(
  it: { id: number; title: string | null; category_word?: string | null },
  how?: { show: boolean; added: boolean },
): NonNullable<RootStackParamList['Stylist']> {
  return {
    entry: how?.added ? 'wardrobe_added' : 'item',
    context: { kind: 'item', id: it.id, label: it.title ?? it.category_word ?? 'Твоя вещь' },
    ...(how?.show ? { ask: { chip: { id: 'ask_item_pair', label: 'С чем носить' } } } : {}),
  };
}
