/**
 * Арифметика лотка «Свопы» (favorites-2026-09-15 §4б, must-fix ux-гейта раунда 3: лоток считал
 * только входящие заявки, «подтверди получение», спор и непрочитанные с экрана не были видны).
 */
import type { Deal } from '../../types/deal';
import { groupDeals } from '../dealGroups';
import { moreLabel, traySummary } from '../swapsTray';

const ME = 7;

const deal = (over: Partial<Deal>): Deal => ({
  id: 1,
  item_id: 1,
  giver_id: ME,
  receiver_id: 99,
  status: 'AGREED',
  accepted_at: null,
  giver_confirmed_at: null,
  receiver_confirmed_at: null,
  disputed_at: null,
  item_title: 'Вещь',
  item_photo_url: null,
  item_group_key: null,
  created_at: null,
  unread_count: 0,
  last_message_at: null,
  settled_by: null,
  post_dispute_opened_at: null,
  post_dispute_resolved_at: null,
  post_dispute_outcome: null,
  post_dispute_available: false,
  ...over,
});

describe('traySummary', () => {
  it('без сделок: «Пока пусто», пилюли нет', () => {
    const s = traySummary([], ME);
    expect(s.subtitle).toBe('Пока пусто');
    expect(s.pill).toBe(0);
    expect(s.urgent).toBeNull();
    expect(traySummary(null, ME).subtitle).toBe('Пока пусто');
  });

  it('«в работе» = все незавершённые, независимо от того, чей ход', () => {
    const s = traySummary(
      [
        deal({ id: 1, status: 'AGREED' }),
        deal({ id: 2, status: 'GIVER_CONFIRMED' }),
        deal({ id: 3, status: 'DISPUTED' }),
        deal({ id: 4, status: 'COMPLETED' }),
        deal({ id: 5, status: 'CANCELLED' }),
      ],
      ME,
    );
    expect(s.inWork).toBe(3);
    expect(s.total).toBe(5);
    expect(s.subtitle).toBe('3 в работе · спор');
  });

  it('пилюля = ответить + подтвердить; подпись перечисляет всё по порядку', () => {
    const s = traySummary(
      [
        // входящая заявка на мою вещь → ответить
        deal({ id: 1, status: 'REQUESTED', giver_id: ME, receiver_id: 2, created_at: '2026-09-16T10:00:00Z' }),
        // моя заявка на чужую вещь → не мой ход
        deal({ id: 2, status: 'REQUESTED', giver_id: 3, receiver_id: ME }),
        // отдающая отметила передачу, я забираю → подтвердить
        deal({ id: 3, status: 'GIVER_CONFIRMED', giver_id: 3, receiver_id: ME, unread_count: 2 }),
        // я отдала, жду подтверждения → не мой ход
        deal({ id: 4, status: 'GIVER_CONFIRMED', giver_id: ME, receiver_id: 4, unread_count: 1 }),
        // завершённая с непрочитанным: чат-квитанция, в счёт не идёт
        deal({ id: 5, status: 'COMPLETED', unread_count: 5 }),
      ],
      ME,
    );
    expect(s.pill).toBe(2);
    expect(s.toAnswer).toBe(1);
    expect(s.toConfirm).toBe(1);
    expect(s.unread).toBe(3);
    expect(s.subtitle).toBe('4 в работе · 1 ответить · 1 подтвердить · 3 новых сообщения');
    expect(s.urgent?.id).toBe(1);
    expect(s.moreCount).toBe(1);
  });

  it('склонение сообщений: 1 новое сообщение · 5 новых сообщений', () => {
    expect(traySummary([deal({ unread_count: 1 })], ME).subtitle).toBe(
      '1 в работе · 1 новое сообщение',
    );
    expect(traySummary([deal({ unread_count: 5 })], ME).subtitle).toBe(
      '1 в работе · 5 новых сообщений',
    );
  });

  it('только история: «N завершённых», а не «0 в работе»', () => {
    expect(traySummary([deal({ status: 'COMPLETED' })], ME).subtitle).toBe('1 завершённая');
    expect(
      traySummary(
        [deal({ id: 1, status: 'COMPLETED' }), deal({ id: 2, status: 'CANCELLED' })],
        ME,
      ).subtitle,
    ).toBe('2 завершённые');
  });

  it('самый срочный: входящая заявка с наименьшим остатком окна, иначе «подтверди получение»', () => {
    const s = traySummary(
      [
        deal({ id: 1, status: 'REQUESTED', giver_id: ME, receiver_id: 2, created_at: '2026-09-16T11:00:00Z' }),
        deal({ id: 2, status: 'REQUESTED', giver_id: ME, receiver_id: 3, created_at: '2026-09-16T09:00:00Z' }),
        deal({ id: 3, status: 'GIVER_CONFIRMED', giver_id: 4, receiver_id: ME }),
      ],
      ME,
    );
    expect(s.urgent?.id).toBe(2);
    expect(s.pill).toBe(3);
    expect(s.moreCount).toBe(2);

    const only = traySummary([deal({ id: 3, status: 'GIVER_CONFIRMED', giver_id: 4, receiver_id: ME })], ME);
    expect(only.urgent?.id).toBe(3);
    expect(only.moreCount).toBe(0);
  });

  it('«и ещё одно» / «и ещё N»', () => {
    expect(moreLabel(1)).toBe('и ещё одно');
    expect(moreLabel(2)).toBe('и ещё 2');
  });
});

describe('groupDeals', () => {
  it('одна группа — без заголовков и с пилюлей роли в строке', () => {
    const { dealRows, showRoleIn } = groupDeals([deal({ id: 1 })], ME);
    expect(dealRows.map((r) => ('header' in r ? r.header : r.id))).toEqual([1]);
    expect(showRoleIn(deal({ id: 1 }))).toBe(true);
  });

  it('«Отдаю» первой, детские своей секцией, завершённые последними с пилюлей роли', () => {
    const rows = [
      deal({ id: 1, giver_id: 2, receiver_id: ME }),
      deal({ id: 2, giver_id: ME, receiver_id: 2 }),
      deal({ id: 3, giver_id: ME, receiver_id: 2, item_group_key: 'KIDS' }),
      deal({ id: 4, status: 'COMPLETED', giver_id: 2, receiver_id: ME }),
    ];
    const { dealRows, showRoleIn } = groupDeals(rows, ME);
    expect(dealRows.map((r) => ('header' in r ? r.header : r.id))).toEqual([
      'Отдаю',
      2,
      'Забираю',
      1,
      'SWAP Kids',
      3,
      'Завершённые',
      4,
    ]);
    expect(showRoleIn(rows[1]!)).toBe(false); // заголовок «Отдаю» роль уже назвал
    expect(showRoleIn(rows[2]!)).toBe(true); // в детской секции роль несёт пилюля
    expect(showRoleIn(rows[3]!)).toBe(true); // завершённые — обе роли вперемешку
  });
});
