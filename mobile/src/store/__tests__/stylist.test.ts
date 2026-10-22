/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики моков читают
   переменные из замыкания. */
/**
 * Стор Нити (волна 4, 6.3, 6.7): очередь неотправленного уходит тем же `client_msg_id`, сбой сети
 * оставляет вопрос в очереди, отказ сервера снимает его с текстом для тоста, выход стирает всё.
 */
class FakeApiError extends Error {
  constructor(
    readonly code: string,
    message = code,
  ) {
    super(message);
  }
}

const getThread = jest.fn();
const sendMessage = jest.fn();
const storage = new Map<string, string>();

jest.mock('../../api/client', () => ({ ApiClientError: FakeApiError }));
jest.mock('../../api/stylist', () => ({
  getStylistThread: (...a: unknown[]) => getThread(...a),
  sendStylistMessage: (...a: unknown[]) => sendMessage(...a),
  retryStylistAnswer: jest.fn(),
  clearStylistThread: jest.fn(() => Promise.resolve()),
}));
jest.mock('@react-native-async-storage/async-storage', () => ({
  __esModule: true,
  default: {
    getItem: (k: string) => Promise.resolve(storage.get(k) ?? null),
    setItem: (k: string, v: string) => Promise.resolve(void storage.set(k, v)),
    removeItem: (k: string) => Promise.resolve(void storage.delete(k)),
  },
}));

import {
  applyStylistAnswer,
  catchUpStylist,
  clearStylist,
  flushStylist,
  markStylistSeen,
  sendStylist,
  setStylistSendErrorHandler,
  useStylist,
  warmStylist,
} from '../stylist';
import type { StylistMessage, StylistThread } from '../../types/stylist';

function msg(p: Partial<StylistMessage> & { id: number }): StylistMessage {
  return {
    author: 'nit',
    kind: 'text',
    status: 'done',
    text: 'ответ',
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

function thread(messages: StylistMessage[] = []): StylistThread {
  return {
    messages,
    has_more: false,
    quota: { left: 5, period_end: null },
    consent: true,
    available: true,
    chips: [],
    context_chips: {},
    memory: false,
  };
}

const settle = () => new Promise((r) => setTimeout(r, 0));

beforeEach(async () => {
  clearStylist();
  storage.clear();
  jest.clearAllMocks();
  getThread.mockResolvedValue(thread());
  warmStylist();
  await settle();
});

it('без связи вопрос ждёт в очереди и уходит тем же client_msg_id', async () => {
  sendMessage.mockRejectedValueOnce(new FakeApiError('network_error'));
  sendStylist({ text: 'Что надеть?' });
  await settle();
  const queued = useStylist.getState().outbox;
  expect(queued).toHaveLength(1);
  expect(queued[0]!.state).toBe('queued');
  const id = (sendMessage.mock.calls[0]![0] as { client_msg_id: string }).client_msg_id;

  sendMessage.mockResolvedValueOnce({
    question: msg({ id: 1, author: 'user', text: 'Что надеть?' }),
    answer: msg({ id: 2, status: 'queued', text: null }),
  });
  await flushStylist();
  expect((sendMessage.mock.calls[1]![0] as { client_msg_id: string }).client_msg_id).toBe(id);
  expect(useStylist.getState().outbox).toHaveLength(0);
  expect(useStylist.getState().messages.map((m) => m.id)).toEqual([1, 2]);
});

it('следующий вопрос уходит, когда ответ готов (один в работе)', async () => {
  sendMessage.mockResolvedValueOnce({
    question: msg({ id: 1, author: 'user' }),
    answer: msg({ id: 2, status: 'queued', text: null }),
  });
  sendStylist({ text: 'первый' });
  await settle();
  sendStylist({ text: 'второй' });
  await settle();
  expect(sendMessage).toHaveBeenCalledTimes(1);
  expect(useStylist.getState().outbox).toHaveLength(1);

  getThread.mockResolvedValue(thread([msg({ id: 1, author: 'user' }), msg({ id: 2 })]));
  sendMessage.mockResolvedValueOnce({
    question: msg({ id: 3, author: 'user' }),
    answer: msg({ id: 4, status: 'queued', text: null }),
  });
  applyStylistAnswer(msg({ id: 2 }));
  await settle();
  await settle();
  expect(sendMessage).toHaveBeenCalledTimes(2);
});

it('отказ сервера снимает вопрос и отдаёт текст экрану', async () => {
  const errors: string[] = [];
  setStylistSendErrorHandler((e) => errors.push(e.code));
  sendMessage.mockRejectedValueOnce(new FakeApiError('stylist_busy', 'Ответ ещё идёт.'));
  sendStylist({ text: 'Что надеть?' });
  await settle();
  expect(useStylist.getState().outbox).toHaveLength(0);
  expect(errors).toEqual(['stylist_busy']);
  setStylistSendErrorHandler(null);
});

it('согласие отозвано — экран переключается на «Включить»', async () => {
  sendMessage.mockRejectedValueOnce(new FakeApiError('stylist_consent'));
  sendStylist({ text: 'Что надеть?' });
  await settle();
  expect(useStylist.getState().consent).toBe(false);
});

it('точка на розе гаснет, когда ответ увиден', async () => {
  applyStylistAnswer(msg({ id: 9 }));
  expect(useStylist.getState().lastSeenId).toBe(0);
  markStylistSeen();
  expect(useStylist.getState().lastSeenId).toBe(9);
});

it('выход стирает переписку, очередь и телефон; поздний ответ прошлого аккаунта не ложится', async () => {
  let release: (v: unknown) => void = () => undefined;
  sendMessage.mockReturnValueOnce(new Promise((r) => (release = r)));
  sendStylist({ text: 'личное' });
  await settle();
  expect(storage.has('swap.stylist.v1')).toBe(true);
  clearStylist();
  release({ question: msg({ id: 1, author: 'user' }), answer: msg({ id: 2 }) });
  await settle();
  expect(useStylist.getState().messages).toEqual([]);
  expect(useStylist.getState().outbox).toEqual([]);
  expect(storage.has('swap.stylist.v1')).toBe(false);
  // Сессия закрыта — в сеть не ходим.
  getThread.mockClear();
  await catchUpStylist();
  expect(getThread).not.toHaveBeenCalled();
});

it('холодный старт: очередь с телефона снова ждёт отправки', async () => {
  clearStylist();
  storage.set(
    'swap.stylist.v1',
    JSON.stringify({
      messages: [msg({ id: 1, author: 'user' })],
      outbox: [
        {
          localId: -1,
          body: { client_msg_id: 'abc-123-def', text: 'офлайн' },
          context: null,
          photoUri: null,
          createdAt: '2026-10-22T10:00:00Z',
          state: 'sending',
        },
      ],
      lastSeenId: 0,
    }),
  );
  getThread.mockRejectedValueOnce(new FakeApiError('network_error'));
  warmStylist();
  await settle();
  expect(useStylist.getState().outbox[0]!.state).toBe('queued');
  expect(useStylist.getState().messages.map((m) => m.id)).toEqual([1]);
});
