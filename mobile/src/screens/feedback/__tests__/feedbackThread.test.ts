/**
 * D-72, «история обращений и ответы команды». Замки на решения экрана, а не на вёрстку.
 *
 * Почему именно эти пять: каждое из них уже ломалось в этом коде на других экранах, и чинилось
 * там же правилом, вынесенным из разметки.
 *
 *   1. ВЕТКА ЭКРАНА. «Ещё грузим» притворялось пустотой в публичном профиле (B-86) и говорило
 *      человеку неправду о ДРУГОМ человеке. Здесь цена выше: пустота показывает ФОРМУ, и
 *      вернувшийся начнёт печатать в неё вместо того, чтобы прочитать ответ.
 *   2. СТАТУСНАЯ СТРОКА. Молчание — источник ощущения «меня игнорируют». Пока ответа нет, каждый
 *      статус обязан говорить словами; как только ответ есть, строка обязана исчезнуть, иначе
 *      человек читает про одно и то же дважды.
 *   3. ТОЧКА. Ею управляет серверный флаг, а не догадка клиента: курсор переживает переустановку
 *      и второе устройство, и локальная память о прочитанном разошлась бы с ним молча.
 *   4. КОГДА ГАСИТЬ. «Открыл список» ≠ «прочитал»: в списке видно три строки СВОЕГО текста.
 *   5. АВТОР РЕПЛИКИ. Личность модератора наружу не отдаётся — в типе нет и не заводится поля,
 *      которое можно было бы случайно отрисовать.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import type { FeedbackThread } from '../../../api/feedback';
import { formatDayMonth } from '../../../lib/format';
import {
  FEEDBACK_KINDS,
  feedbackKindLabel,
  feedbackScreenState,
  feedbackStatusLine,
  feedbackSummaryLine,
  hasUnreadReply,
  isHistoryUnsupported,
  markThreadRead,
  shouldMarkRead,
  threadHasReply,
  threadReplies,
} from '../feedbackThread';

const thread = (patch: Partial<FeedbackThread> = {}): FeedbackThread => ({
  id: 1,
  kind: 'BUG',
  text: 'Не грузится лента',
  status: 'NEW',
  created_at: '2026-08-20T10:00:00Z',
  resolved_at: null,
  ...patch,
});

const reply = (id = 10) => ({ id, text: 'Починили, спасибо!', created_at: '2026-08-21T09:00:00Z' });

const read = (rel: string): string => {
  const src = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
  expect(src.length).toBeGreaterThan(0);
  return src;
};

// ── 1. ветка экрана ─────────────────────────────────────────────────────────────────────────────

describe('какой экран показываем', () => {
  it('пока первая страница летит — грузим, а не форма и не ошибка', () => {
    expect(feedbackScreenState({ threads: null, failed: false })).toBe('loading');
  });

  it('первая страница не приехала — говорим об ошибке', () => {
    expect(feedbackScreenState({ threads: null, failed: true })).toBe('failed');
  });

  it('обращений нет — экран это форма', () => {
    expect(feedbackScreenState({ threads: [], failed: false })).toBe('compose');
  });

  it('обращения есть — список', () => {
    expect(feedbackScreenState({ threads: [thread()], failed: false })).toBe('list');
  });

  it('упавший перезаход не стирает уже показанный список', () => {
    // Человек вернулся на экран без сети. Показать ему стену ошибки вместо его же переписки,
    // которая никуда не делась, — хуже самой ошибки.
    expect(feedbackScreenState({ threads: [thread()], failed: true })).toBe('list');
  });

  it('«пусто» ни при каких условиях не наступает, пока страницы нет', () => {
    // Это и есть баг B-86, перенесённый на новый экран: там он врал про чужой профиль, здесь
    // подсунул бы форму поверх непрочитанного ответа.
    for (const failed of [false, true]) {
      expect(feedbackScreenState({ threads: null, failed })).not.toBe('compose');
    }
  });

  it('бэк без истории (404/405) — это «истории нет», а не отказ', () => {
    // OTA доезжает раньше деплоя бэка. Форма обязана работать и в этот промежуток.
    expect(isHistoryUnsupported(404)).toBe(true);
    expect(isHistoryUnsupported(405)).toBe(true);
    expect(isHistoryUnsupported(500)).toBe(false);
    expect(isHistoryUnsupported(0)).toBe(false); // транспортный отказ — именно отказ
    expect(isHistoryUnsupported(401)).toBe(false);
  });

  it('экран ветвится этим правилом, а не разметкой', () => {
    const src = read('screens/feedback/FeedbackScreen.tsx');
    expect(src).toContain('feedbackScreenState({ threads, failed })');
    // Форма — тот же компонент, что и по «Написать ещё»: два входа не должны разъезжаться.
    expect(src).toContain("if (state === 'compose') return <FeedbackComposeScreen />;");
    // 404 не должен доехать до ветки «ошибка».
    expect(src).toContain('isHistoryUnsupported(e.status)');
    // Своей копии формы у списка нет — только один компонент на оба входа.
    expect(src).not.toContain('TextInput');
  });

  it('порядок списка не трогаем: он серверный, новые сверху', () => {
    // Поднять непрочитанные наверх — значит переставить карточки под пальцем и сломать
    // пространственную память: человек ищет своё обращение там, где видел его в прошлый раз.
    const src = read('screens/feedback/FeedbackScreen.tsx');
    expect(src).not.toContain('.sort(');
    expect(src).not.toContain('has_unread_reply ?');
  });

  it('«написать ещё» живёт иконкой в шапке, а не кнопкой над списком', () => {
    // Полоса внизу читалась бы как поле чата (треда тут нет), FAB над тремя карточками
    // навязывает «пиши ещё».
    const src = read('screens/feedback/FeedbackScreen.tsx');
    expect(src).toContain('headerRight={');
    expect(src).toContain('name="create-outline"');
    expect(src).toContain("accessibilityLabel=\"Написать нам\"");
  });
});

// ── 2. статусная строка ─────────────────────────────────────────────────────────────────────────

describe('что написано, пока ответа нет', () => {
  it('NEW', () => {
    expect(feedbackStatusLine(thread({ status: 'NEW' }))).toBe('Отправлено. Скоро прочитаем.');
  });

  it('SEEN', () => {
    expect(feedbackStatusLine(thread({ status: 'SEEN' }))).toBe(
      'Прочитали — ответим, как разберёмся.',
    );
  });

  it('DONE без единого ответа — край у старых строк, и он тоже говорит словами', () => {
    expect(feedbackStatusLine(thread({ status: 'DONE', replies: [] }))).toBe('Учли, спасибо.');
  });

  it('ни один статус не молчит', () => {
    for (const status of ['NEW', 'SEEN', 'DONE'] as const) {
      expect(feedbackStatusLine(thread({ status }))).not.toBeNull();
    }
  });

  it('есть ответ — строка исчезает при ЛЮБОМ статусе: её заменяет врезка', () => {
    for (const status of ['NEW', 'SEEN', 'DONE'] as const) {
      expect(feedbackStatusLine(thread({ status, replies: [reply()] }))).toBeNull();
    }
  });

  it('старый бэк без поля replies читается как «ответов нет», а не падает', () => {
    const old = thread();
    expect(threadReplies(old)).toEqual([]);
    expect(threadHasReply(old)).toBe(false);
    expect(feedbackStatusLine(old)).toBe('Отправлено. Скоро прочитаем.');
  });

  it('карточка берёт строку из правила, а не пишет свою', () => {
    const src = read('components/feedback/FeedbackThreadCard.tsx');
    expect(src).toContain('feedbackSummaryLine({ thread, expanded })');
    for (const copy of ['Отправлено. Скоро прочитаем.', 'Учли, спасибо.', 'ответила']) {
      expect(src).not.toContain(copy);
    }
  });
});

describe('мета-строка карточки', () => {
  it('без ответа — статус, и он одинаков в свёрнутой и развёрнутой', () => {
    for (const expanded of [false, true]) {
      expect(feedbackSummaryLine({ thread: thread({ status: 'SEEN' }), expanded })).toBe(
        'Прочитали — ответим, как разберёмся.',
      );
    }
  });

  it('свёрнутая карточка с ответом говорит, что ответ есть', () => {
    // Иначе точка в профиле ведёт в список, где визуально не изменилось ничего.
    expect(
      feedbackSummaryLine({ thread: thread({ replies: [reply()] }), expanded: false }),
    ).toBe('Команда SWAP ответила');
  });

  it('развёрнутая карточка с ответом молчит — ниже стоит врезка', () => {
    expect(feedbackSummaryLine({ thread: thread({ replies: [reply()] }), expanded: true })).toBeNull();
  });

  it('«ответила» не появляется там, где ответа нет', () => {
    // Регресс-замок: строка мета-ряда и подпись для скринридера берутся из ОДНОГО правила, и
    // «ответила» у необработанного обращения было бы прямой ложью в озвучке.
    for (const expanded of [false, true]) {
      expect(feedbackSummaryLine({ thread: thread({ status: 'NEW' }), expanded })).not.toContain(
        'ответила',
      );
    }
  });

  it('карточка озвучивает ровно то, что показывает', () => {
    const src = read('components/feedback/FeedbackThreadCard.tsx');
    // Одно вычисление на разметку и на accessibilityLabel — разъехаться им негде.
    expect(src.match(/feedbackSummaryLine\(/g)).toHaveLength(1);
    expect(src).toContain('unread ? \'есть новый ответ\' : summary');
  });
});

// ── 3. точка непрочитанного ─────────────────────────────────────────────────────────────────────

describe('точка непрочитанного', () => {
  it('зажигается серверным флагом', () => {
    expect(hasUnreadReply([thread({ has_unread_reply: true, replies: [reply()] })])).toBe(true);
  });

  it('без флага не горит — в том числе когда ответ есть и уже прочитан', () => {
    expect(hasUnreadReply([thread({ has_unread_reply: false, replies: [reply()] })])).toBe(false);
    expect(hasUnreadReply([thread({ replies: [reply()] })])).toBe(false); // старый бэк без поля
    expect(hasUnreadReply([])).toBe(false);
    expect(hasUnreadReply(null)).toBe(false);
  });

  it('хватает одного непрочитанного среди прочитанных — счётчик не нужен', () => {
    expect(
      hasUnreadReply([
        thread({ id: 1, has_unread_reply: false }),
        thread({ id: 2, has_unread_reply: true }),
        thread({ id: 3, has_unread_reply: false }),
      ]),
    ).toBe(true);
  });

  it('прочитанное снимается только с того обращения, которое открыли', () => {
    const before = [
      thread({ id: 1, has_unread_reply: true }),
      thread({ id: 2, has_unread_reply: true }),
    ];
    const after = markThreadRead(before, 1);
    expect(after.map((t) => t.has_unread_reply)).toEqual([false, true]);
    // Исходный список не мутируем: экран держит его в state.
    expect(before.map((t) => t.has_unread_reply)).toEqual([true, true]);
  });

  it('профиль рисует «Есть ответ» по флагу стора, а текст пункта не трогает', () => {
    const src = read('screens/profile/Profile2Screen.tsx');
    expect(src).toContain('{feedbackUnread === true ? (');
    expect(src).toContain('<Text style={styles.answerText}>Есть ответ</Text>');
    expect(src).toContain('<Text style={styles.rowTitle}>Написать нам</Text>');
  });
});

// ── 4. когда зовём /read ────────────────────────────────────────────────────────────────────────

describe('когда гасим непрочитанное', () => {
  const unreadThread = thread({ replies: [reply()], has_unread_reply: true });

  it('на разворачивании карточки с непрочитанным ответом', () => {
    expect(shouldMarkRead({ expanding: true, thread: unreadThread })).toBe(true);
  });

  it('НЕ на сворачивании', () => {
    expect(shouldMarkRead({ expanding: false, thread: unreadThread })).toBe(false);
  });

  it('НЕ у карточки без ответа: читать нечего', () => {
    expect(shouldMarkRead({ expanding: true, thread: thread({ has_unread_reply: true }) })).toBe(
      false,
    );
  });

  it('НЕ повторно у уже прочитанного', () => {
    expect(
      shouldMarkRead({ expanding: true, thread: thread({ replies: [reply()] }) }),
    ).toBe(false);
    expect(
      shouldMarkRead({
        expanding: true,
        thread: thread({ replies: [reply()], has_unread_reply: false }),
      }),
    ).toBe(false);
  });

  it('экран зовёт /read из разворачивания, а не из загрузки списка', () => {
    const src = read('screens/feedback/FeedbackScreen.tsx');
    // Единственный вызов ручки — внутри toggle, за правилом shouldMarkRead.
    expect(src.match(/markFeedbackRead\(/g)).toHaveLength(1);
    const toggle = src.slice(src.indexOf('const toggle ='));
    expect(toggle).toContain('shouldMarkRead({ expanding, thread })');
    expect(toggle).toContain('markFeedbackRead(thread.id)');
    // Загрузка первой страницы про прочтение не знает вовсе — «открыл список» ≠ «прочитал».
    const loadFirst = src.slice(src.indexOf('const loadFirst ='), src.indexOf('useFocusEffect('));
    expect(loadFirst).not.toContain('markFeedbackRead');
  });
});

// ── 5. у реплики нет автора ─────────────────────────────────────────────────────────────────────

describe('личность модератора наружу не отдаётся', () => {
  const AUTHOR_KEYS = [
    'author',
    'user_id',
    'user_name',
    'moderator',
    'moderator_id',
    'admin',
    'sender_id',
    'avatar_url',
    'name',
  ];

  it('в типе реплики нет ни одного поля про автора', () => {
    const src = read('api/feedback.ts');
    const iface = src.slice(
      src.indexOf('export interface FeedbackReply'),
      src.indexOf('export interface FeedbackThread'),
    );
    expect(iface).toContain('id: number');
    expect(iface).toContain('text: string');
    expect(iface).toContain('created_at: string');
    for (const key of AUTHOR_KEYS) {
      expect(iface).not.toContain(`${key}:`);
    }
  });

  it('врезка подписана командой, а не человеком, и это не чат-пузырь', () => {
    const src = read('components/feedback/FeedbackThreadCard.tsx');
    expect(src).toContain('Команда SWAP');
    // «Поддержка» обещает смены операторов и SLA, которых нет.
    expect(src).not.toContain('Поддержка');
    // Пузыри чата сделки сюда не переезжают: лево/право обещают диалог, а треда нет by design.
    expect(src).not.toContain('ChatBubble');
    // Side-stripe-бордер стоит в DESIGN.md в списке запрещённых прямым текстом.
    expect(src).not.toContain('borderLeftWidth');
  });
});

// ── дата ───────────────────────────────────────────────────────────────────────────────────────

describe('дата обращения', () => {
  const now = new Date('2026-08-30T12:00:00');

  it('в текущем году — без года: «2026» в каждой строке было бы шумом', () => {
    expect(formatDayMonth('2026-08-20T10:00:00', now)).toBe('20 августа');
  });

  it('прошлогоднее — с годом: иначе оно читается как позавчерашнее', () => {
    expect(formatDayMonth('2025-12-31T10:00:00', now)).toBe('31 декабря 2025');
  });

  it('мусор с сервера не роняет карточку', () => {
    expect(formatDayMonth('', now)).toBe('');
    expect(formatDayMonth('не дата', now)).toBe('');
  });
});

// ── лейблы вида ─────────────────────────────────────────────────────────────────────────────────

describe('вид обращения', () => {
  it('тег на карточке и выбор в форме подписаны одинаково', () => {
    expect(feedbackKindLabel('BUG')).toBe('Что-то сломалось');
    expect(feedbackKindLabel('WISH')).toBe('Пожелание');
    expect(feedbackKindLabel('OTHER')).toBe('Другое');
    expect(FEEDBACK_KINDS.map((k) => k.value)).toEqual(['BUG', 'WISH', 'OTHER']);
  });

  it('форма берёт лейблы из того же списка, а не из своей копии', () => {
    const src = read('screens/feedback/FeedbackComposeScreen.tsx');
    expect(src).toContain("import { FEEDBACK_KINDS as KINDS } from './feedbackThread'");
    expect(src).not.toContain("label: 'Что-то сломалось'");
  });
});
