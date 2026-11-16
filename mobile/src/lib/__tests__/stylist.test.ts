/**
 * Нить (волна 4, 6.7): правила экрана без React — слияние переписки, непрочитанное для розы,
 * реплики, чип вещи с фото, раскладка образа.
 */
import {
  ROUTE_CHIPS,
  accusative,
  askItemParams,
  bubbles,
  chipLabel,
  dayLabel,
  hasUnread,
  limitTitle,
  mergeMessages,
  pendingAnswer,
  roseQuote,
  stageItems,
} from '../stylist';
import type { StylistLook, StylistMessage } from '../../types/stylist';

function msg(p: Partial<StylistMessage> & { id: number }): StylistMessage {
  return {
    author: 'nit',
    kind: 'text',
    status: 'done',
    text: null,
    created_at: '2026-10-22T10:00:00Z',
    reply_to: null,
    context: null,
    photo_url: null,
    photo_gone: false,
    looks: [],
    shop_line: null,
    chips: [],
    failure: null,
    reported: false,
    ...p,
  };
}

const LOOK: StylistLook = {
  n: 0,
  look_id: null,
  reaction: null,
  reasons: [],
  off_weather: false,
  members: [
    { slot: 'TOP', role: 'own', wardrobe_item_id: 7, product_id: null, image: 'https://x/7.png', word: 'свитер', gone: false },
    { slot: 'BOTTOM', role: 'fill', wardrobe_item_id: null, product_id: 90, image: 'https://x/90.png', word: 'брюки', gone: false },
    { slot: 'OUTERWEAR', role: 'photo', wardrobe_item_id: null, product_id: null, image: null, word: 'жилет', gone: false },
  ],
};

it('слияние по id: свежее заменяет своё, порядок по возрастанию', () => {
  const a = msg({ id: 2, status: 'answering' });
  const merged = mergeMessages([msg({ id: 1, author: 'user' }), a], [msg({ id: 3 }), { ...a, status: 'done' }]);
  expect(merged.map((m) => m.id)).toEqual([1, 2, 3]);
  expect(merged[1]!.status).toBe('done');
});

it('непрочитанное — готовый ответ новее увиденного; ответ в работе точку не зажигает', () => {
  const list = [msg({ id: 1, author: 'user' }), msg({ id: 2 }), msg({ id: 4, status: 'answering' })];
  expect(hasUnread(list, 0)).toBe(true);
  expect(hasUnread(list, 2)).toBe(false);
  expect(pendingAnswer(list)?.id).toBe(4);
});

it('роза цитирует первый пузырь последнего ответа одной строкой', () => {
  const list = [msg({ id: 2, text: 'Помню платье\nс пальто.\n\nВторой пузырь.' })];
  expect(roseQuote(list)).toBe('«Помню платье с пальто.»');
  expect(roseQuote([])).toBeNull();
  // Служебная приставка («Своих вещей пока не вижу…») — не реплика: цитируем следующую.
  const saved = [msg({ id: 3, text: 'Своих вещей пока не вижу, собираю из сохранённого и магазинов.\n\nВот пара вариантов.' })];
  expect(roseQuote(saved)).toBe('«Вот пара вариантов.»');
  const joined = [msg({ id: 4, text: 'Про фигуру не советую. Своих вещей пока не вижу, собираю из сохранённого и магазинов.\n\nПальто с джинсами.' })];
  expect(roseQuote(joined)).toBe('«Пальто с джинсами.»');
});

it('реплики: пустая строка делит пузыри, не больше трёх', () => {
  expect(bubbles('а\n\nб\n\n\nв\n\nг')).toEqual(['а', 'б', 'в']);
  expect(bubbles(null)).toEqual([]);
});

it('«Добавить вещь в Шкаф» называет вещь с фото', () => {
  const answer = msg({ id: 5, looks: [LOOK] });
  expect(chipLabel({ id: 'add_photo_item', label: 'Добавить вещь в Шкаф' }, answer)).toBe('Добавить жилет в Шкаф');
  expect(chipLabel({ id: 'more', label: 'Ещё варианты' }, answer)).toBe('Ещё варианты');
  // Женский род — в винительном («Добавить юбка в Шкаф», tester 22.10).
  expect(accusative('юбка')).toBe('юбку');
  expect(accusative('пальто')).toBe('пальто');
  expect(accusative('джинсы')).toBe('джинсы');
  expect(accusative('юбка миди')).toBe('юбку миди');
});

it('раскладка: вещь с фото не ложится на сцену, товар — отрицательным id', () => {
  const items = stageItems(LOOK);
  expect(items.map((i) => i.item.id)).toEqual([7, -90]);
  expect(items.map((i) => i.slot)).toEqual(['TOP', 'BOTTOM']);
});

it('разделитель дня: «Сегодня» или число месяцем', () => {
  const now = new Date('2026-10-22T12:00:00');
  expect(dayLabel(new Date('2026-10-22T09:00:00').toISOString(), now)).toBe('Сегодня');
  expect(dayLabel(new Date('2026-10-08T09:00:00').toISOString(), now)).toBe('8 октября');
});

// ── SPEC-0-1: мягкий лимит (2.4) и входы «с чем носить» (шаг 3) ─────────────────────────────

describe('limitTitle', () => {
  const now = Date.parse('2026-11-16T15:00:00Z');
  it('далеко до полуночи — «завтра»', () => {
    expect(limitTitle('2026-11-16T21:00:00Z', now)).toBe('Нить снова ответит завтра');
  });
  it('меньше шести часов — часы, округление вверх и не меньше одного', () => {
    expect(limitTitle('2026-11-16T20:30:00Z', now)).toBe('Нить снова ответит через 6 ч');
    expect(limitTitle('2026-11-16T15:10:00Z', now)).toBe('Нить снова ответит через 1 ч');
  });
  it('времени нет или оно прошло — «завтра», без отрицательных часов', () => {
    expect(limitTitle(null, now)).toBe('Нить снова ответит завтра');
    expect(limitTitle('2026-11-16T14:00:00Z', now)).toBe('Нить снова ответит завтра');
  });
});

describe('askItemParams', () => {
  const item = { id: 7, title: null, category_word: 'свитер' };
  it('из карточки вещи — вещь контекстом, вопрос не уходит сам', () => {
    expect(askItemParams(item, { show: false, added: false })).toEqual({
      entry: 'item',
      context: { kind: 'item', id: 7, label: 'свитер' },
    });
  });
  it('кнопка после добавления — свой вход и готовый вопрос', () => {
    const p = askItemParams({ ...item, title: 'Серый свитер' }, { show: true, added: true });
    expect(p.entry).toBe('wardrobe_added');
    expect(p.context?.label).toBe('Серый свитер');
    expect(p.ask?.chip.id).toBe('ask_item_pair');
  });
  it('«С чем носить…» — переход на клиенте, серверу не шлётся', () => {
    expect(ROUTE_CHIPS.has('pick_item')).toBe(true);
  });
});
