/**
 * Таблица статусов сделки по ролям (favorites-2026-09-15 §4б, решение владельца) и граница
 * суток для «Отметь передачу» у отдающей.
 *
 * ПОЧЕМУ ЭТО ТЕСТ. Подпись читают три места (строка списка, лоток, шапка чата), и одно из них
 * могло бы молча остаться с прежним «Договорились» или «Ждём получателя». Таблица здесь
 * литеральная: производная от самой функции проверяла бы её саму собой.
 */
import { color } from '../../theme';
import type { ChatMessage, DealStatus } from '../../types/deal';
import type { DealRole } from '../deal';
import {
  chatReceipt,
  closedChatLine,
  mergeFreshPage,
  newestPartnerMessageId,
  dealStatusLabel,
  GIVER_AGREED_NUDGE_HOURS,
  giverAgreedNudge,
  statusChip,
} from '../deal';

const ROLES: (DealRole | null | undefined)[] = ['giver', 'receiver', null, undefined];

describe('dealStatusLabel', () => {
  const TABLE: Record<DealStatus, { giver: string; receiver: string; none: string }> = {
    REQUESTED: {
      giver: 'Ждём ответа хозяйки',
      receiver: 'Ждём ответа хозяйки',
      none: 'Ждём ответа хозяйки',
    },
    AGREED: { giver: 'Договариваетесь', receiver: 'Договариваетесь', none: 'Договариваетесь' },
    GIVER_CONFIRMED: {
      giver: 'Ждём подтверждения',
      receiver: 'Подтверди получение',
      none: 'Ждём подтверждения',
    },
    DISPUTED: { giver: 'Открыт спор', receiver: 'Открыт спор', none: 'Открыт спор' },
    COMPLETED: { giver: 'Отдала', receiver: 'Забрала', none: 'Передано' },
    CANCELLED: { giver: 'Отменена', receiver: 'Отменена', none: 'Отменена' },
  };

  it.each(Object.keys(TABLE) as DealStatus[])('%s: подпись по роли из таблицы', (status) => {
    const row = TABLE[status];
    expect(dealStatusLabel(status, 'giver')).toBe(row.giver);
    expect(dealStatusLabel(status, 'receiver')).toBe(row.receiver);
    expect(dealStatusLabel(status, null)).toBe(row.none);
    expect(dealStatusLabel(status)).toBe(row.none);
  });

  it('прежних подписей больше нет ни у одной роли', () => {
    const all = (Object.keys(TABLE) as DealStatus[]).flatMap((s) =>
      ROLES.map((r) => dealStatusLabel(s, r)),
    );
    for (const stale of ['Договорились', 'Ждём получателя', 'Твой ход', 'Запрос', 'хозяина']) {
      expect(all.some((l) => l.includes(stale))).toBe(false);
    }
  });

  it('в подписях нет длинного тире', () => {
    for (const s of Object.keys(TABLE) as DealStatus[]) {
      for (const r of ROLES) expect(dealStatusLabel(s, r)).not.toContain('—');
    }
  });
});

describe('statusChip', () => {
  it('COMPLETED у получательницы — роза «беру», у отдающей и без роли — зелёный «отдаю»', () => {
    expect(statusChip('COMPLETED', 'receiver')).toEqual({
      bg: color.accentTint,
      fg: color.accentDeep,
    });
    expect(statusChip('COMPLETED', 'giver')).toEqual({ bg: color.giveTint, fg: color.giveDeep });
    expect(statusChip('COMPLETED')).toEqual({ bg: color.giveTint, fg: color.giveDeep });
  });

  it('DISPUTED — чернила на sunk в обеих ролях', () => {
    for (const r of ROLES) {
      expect(statusChip('DISPUTED', r)).toEqual({ bg: color.surfaceSunk, fg: color.ink });
    }
  });

  it('остальные статусы роли не замечают', () => {
    for (const s of ['REQUESTED', 'AGREED', 'GIVER_CONFIRMED', 'CANCELLED'] as DealStatus[]) {
      const base = statusChip(s);
      for (const r of ROLES) expect(statusChip(s, r)).toEqual(base);
    }
  });
});

describe('giverAgreedNudge', () => {
  const H = 3_600_000;
  const acceptedAt = '2026-09-10T12:00:00Z';
  const t0 = Date.parse(acceptedAt);

  it('первые сутки после принятия — тихо (null)', () => {
    expect(giverAgreedNudge(acceptedAt, t0)).toBeNull();
    expect(giverAgreedNudge(acceptedAt, t0 + 12 * H)).toBeNull();
    expect(giverAgreedNudge(acceptedAt, t0 + GIVER_AGREED_NUDGE_HOURS * H - 1)).toBeNull();
  });

  it('ровно через сутки появляется «договорились 1 день назад»', () => {
    expect(giverAgreedNudge(acceptedAt, t0 + 24 * H)).toBe('договорились 1 день назад');
    expect(giverAgreedNudge(acceptedAt, t0 + 47 * H)).toBe('договорились 1 день назад');
  });

  it('склонение: 2 дня · 5 дней · 11 дней · 21 день · 22 дня', () => {
    const D = 24 * H;
    expect(giverAgreedNudge(acceptedAt, t0 + 2 * D)).toBe('договорились 2 дня назад');
    expect(giverAgreedNudge(acceptedAt, t0 + 5 * D)).toBe('договорились 5 дней назад');
    expect(giverAgreedNudge(acceptedAt, t0 + 11 * D)).toBe('договорились 11 дней назад');
    expect(giverAgreedNudge(acceptedAt, t0 + 21 * D)).toBe('договорились 21 день назад');
    expect(giverAgreedNudge(acceptedAt, t0 + 22 * D)).toBe('договорились 22 дня назад');
  });

  it('без даты или с мусором — напоминания нет', () => {
    expect(giverAgreedNudge(null, t0)).toBeNull();
    expect(giverAgreedNudge('не дата', t0)).toBeNull();
  });
});

describe('closedChatLine: исход закрытой сделки называется один раз (owner 2026-10-01)', () => {
  const base = { partnerName: 'Лена Петрова', settledBy: null, lastIsSystem: false } as const;

  it('отмена с системным сообщением: футер исход не пересказывает', () => {
    expect(
      closedChatLine({ ...base, status: 'CANCELLED', role: 'receiver', lastIsSystem: true }),
    ).toEqual({ text: 'Чат сохранён как история.', tone: 'muted' });
  });

  it('отмена без системного сообщения (отказ на заявку): футер называет исход сам', () => {
    expect(closedChatLine({ ...base, status: 'CANCELLED', role: 'receiver' })?.text).toBe(
      'Сделка отменена. Чат сохранён.',
    );
  });

  it('отдающей тёплая строка с именем при любом завершении', () => {
    for (const settledBy of ['RECEIVER', 'AUTO', 'ADMIN'] as const) {
      expect(
        closedChatLine({ ...base, status: 'COMPLETED', role: 'giver', settledBy, lastIsSystem: true }),
      ).toEqual({ text: 'Лена забрала вещь. Спасибо, что отдала!', tone: 'give' });
    }
  });

  it('получательнице тёплая строка только после её «Я забрала»', () => {
    expect(
      closedChatLine({ ...base, status: 'COMPLETED', role: 'receiver', settledBy: 'RECEIVER' }),
    ).toEqual({ text: 'Лена отдала тебе вещь. Спасибо!', tone: 'take' });
    // Автозачёт: над ссылкой «Вещь не получена?» «Спасибо!» спорило бы с ней.
    expect(
      closedChatLine({
        ...base,
        status: 'COMPLETED',
        role: 'receiver',
        settledBy: 'AUTO',
        lastIsSystem: true,
      }),
    ).toEqual({ text: 'Чат сохранён как история.', tone: 'muted' });
    // Решение модератора без системного сообщения.
    expect(
      closedChatLine({ ...base, status: 'COMPLETED', role: 'receiver', settledBy: 'ADMIN' })?.text,
    ).toBe('Сделка завершена. Чат сохранён.');
  });

  it('без имени — нейтральные формы', () => {
    expect(
      closedChatLine({ ...base, partnerName: null, status: 'COMPLETED', role: 'giver' })?.text,
    ).toBe('Вещь передана. Спасибо, что отдала!');
  });

  it('заявка ещё ждёт ответа: исхода нет, строки нет', () => {
    expect(closedChatLine({ ...base, status: 'REQUESTED', role: 'receiver' })).toBeNull();
  });
});

// ── D-174: галки прочтения ─────────────────────────────────────────────────────────────────────

const ME = 7;
const HER = 9;

function msg(id: number, sender: number | null, extra: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id,
    sender_id: sender,
    text: 'т',
    created_at: '2026-10-01T10:00:00Z',
    image_status: 'none',
    image_url: null,
    image_w: null,
    image_h: null,
    image_blurhash: null,
    ...extra,
  };
}

describe('chatReceipt', () => {
  const ctx = { userId: ME, status: 'AGREED' as DealStatus, partnerReadUpTo: 0 };

  it('своё отправленное — одна галка, прочитанное по флагу истории — две', () => {
    expect(chatReceipt(msg(5, ME), ctx)).toBe('sent');
    expect(chatReceipt(msg(5, ME, { read_by_partner: true }), ctx)).toBe('read');
  });

  it('знак из WS делает двойными все мои сообщения до него, и только их', () => {
    const live = { ...ctx, partnerReadUpTo: 5 };
    expect(chatReceipt(msg(5, ME), live)).toBe('read');
    expect(chatReceipt(msg(6, ME), live)).toBe('sent');
  });

  it('флаг из истории не снимается, даже если WS-знака ещё нет', () => {
    expect(chatReceipt(msg(5, ME, { read_by_partner: true }), { ...ctx, partnerReadUpTo: 0 })).toBe(
      'read',
    );
  });

  it('чужое, системное и неотправленное фото — без галки', () => {
    expect(chatReceipt(msg(5, HER), ctx)).toBeNull();
    expect(chatReceipt(msg(5, null), ctx)).toBeNull();
    expect(chatReceipt(msg(-1, ME, { pending: { uri: 'file://x', failed: false } }), ctx)).toBeNull();
  });

  it('после отмены галок нет совсем (legal-гейт), в завершённой — остаются', () => {
    const read = msg(5, ME, { read_by_partner: true });
    expect(chatReceipt(read, { ...ctx, status: 'CANCELLED' })).toBeNull();
    expect(chatReceipt(msg(6, ME), { ...ctx, status: 'CANCELLED' })).toBeNull();
    expect(chatReceipt(read, { ...ctx, status: 'COMPLETED' })).toBe('read');
  });

  it('без профиля (userId ещё не загружен) галку не угадываем', () => {
    expect(chatReceipt(msg(5, ME), { ...ctx, userId: null })).toBeNull();
  });
});

describe('newestPartnerMessageId', () => {
  it('берёт новейшее сообщение СОБЕСЕДНИКА, не своё и не системное', () => {
    const list = [msg(12, ME), msg(11, null), msg(10, HER), msg(8, HER), msg(-3, ME)];
    expect(newestPartnerMessageId(list, ME)).toBe(10);
  });

  it('нечего отмечать — null (без вызова сервера)', () => {
    expect(newestPartnerMessageId([msg(3, ME), msg(2, null)], ME)).toBeNull();
    expect(newestPartnerMessageId(null, ME)).toBeNull();
    expect(newestPartnerMessageId([msg(3, HER)], null)).toBeNull();
  });
});

describe('mergeFreshPage', () => {
  it('новое — сверху, галки — из свежей страницы, показанные строки не подменяются', () => {
    const photo = msg(4, ME, { image_status: 'ready', image_url: 'https://old' });
    const cur = [msg(5, HER), photo];
    const page = [
      msg(6, HER),
      msg(5, HER),
      { ...photo, image_url: 'https://new', read_by_partner: true },
    ];
    const merged = mergeFreshPage(cur, page);
    expect(merged.map((m) => m.id)).toEqual([6, 5, 4]);
    expect(merged[2]?.read_by_partner).toBe(true);
    expect(merged[2]?.image_url).toBe('https://old'); // кадр не перекачивается
  });

  it('ничего нового — тот же массив (без лишнего рендера), галку не снимает', () => {
    const cur = [msg(5, ME, { read_by_partner: true })];
    expect(mergeFreshPage(cur, [msg(5, ME, { read_by_partner: false })])).toBe(cur);
  });
});
