/**
 * Потолок ожидания и разбор транспортных ошибок в `api()`.
 *
 * Это регрессионный тест на конкретную жалобу живого человека (owner-фидбэк 2026-08-22:
 * «выбрала Казань — приложение крутит лоадер и ничего не происходит»). `api()` был единственной
 * из трёх обёрток без таймаута, и на «полуживой» сети висел до сдачи ОС. Через него ходит почти
 * всё приложение, так что одна недостающая строка давала вечный спиннер где угодно.
 *
 * `react-native` подменён (стор связности подписывается на AppState, нативного модуля в node нет).
 */
jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

import { ApiClientError, api, setTransBorderConsentHandler } from '../client';
import { reportTransport, useConnectivity } from '../../store/connectivity';

type FetchMock = jest.Mock<Promise<unknown>, [string, RequestInit]>;
const mockFetch = (impl: (url: string, init: RequestInit) => Promise<unknown>): FetchMock => {
  const m = jest.fn(impl) as unknown as FetchMock;
  (globalThis as unknown as { fetch: unknown }).fetch = m;
  return m;
};

/** Ответ в форме, достаточной для `api()`: он читает только `ok`, `status`, `statusText`, `text()`. */
const reply = (status: number, body: string) => ({
  ok: status >= 200 && status < 300,
  status,
  statusText: 'x',
  text: async () => body,
});

const realFetch = globalThis.fetch;

beforeEach(() => {
  jest.useFakeTimers();
  // Сначала «связь есть» — это гасит отложенный показ, оставшийся от предыдущего кейса. Стор
  // один на модуль, а `clearAllTimers` обнуляет таймеры jest'а, но не ссылку внутри стора.
  reportTransport(true);
  useConnectivity.setState({ offline: false, recovered: false });
});

afterEach(() => {
  jest.clearAllTimers();
  jest.useRealTimers();
  (globalThis as unknown as { fetch: unknown }).fetch = realFetch;
});

it('обрывает запрос по таймауту, а не ждёт, пока сдастся ОС', async () => {
  // Сеть, которая приняла соединение и молчит: ровно тот случай, когда fetch без потолка висит.
  mockFetch(
    (_url, init) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => {
          const e = new Error('Aborted');
          e.name = 'AbortError';
          reject(e);
        });
      }),
  );

  const call = api('/users/me', { method: 'PATCH' }).catch((e: unknown) => e);
  jest.advanceTimersByTime(15_000);
  const err = await call;

  expect(err).toBeInstanceOf(ApiClientError);
  expect((err as ApiClientError).code).toBe('timeout');
  expect((err as ApiClientError).status).toBe(0); // status 0 = «не доехало», а не «сервер сказал нет»
});

// Путь здесь намеренно нейтральный, хотя проверяется поведение кассы. Тест про ПОТОЛОК, а не про
// конкретную ручку, а любое упоминание платёжного пути в файле вне lib/payments/ роняет гейт
// «на iOS нет ни одного пути к оплате» (Apple 3.1.1, scripts/preflight.sh). Гейт грубый
// сознательно: цена ошибки — снятие приложения из стора, так что подстраивается тест, не гейт.
it('свой потолок уважается — законно долгие вызовы не режутся общим', async () => {
  mockFetch(
    (_url, init) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener('abort', () => {
          const e = new Error('Aborted');
          e.name = 'AbortError';
          reject(e);
        });
      }),
  );

  const call = api('/slow/endpoint', { method: 'POST' }, false, 30_000).catch((e: unknown) => e);
  jest.advanceTimersByTime(15_000);
  // На общем потолке этот вызов уже был бы оборван — а он ещё ждёт.
  expect(useConnectivity.getState().offline).toBe(false);
  jest.advanceTimersByTime(15_000);
  expect(((await call) as ApiClientError).code).toBe('timeout');
});

it('обрыв сети приходит как ApiClientError, а не сырой TypeError', async () => {
  mockFetch(async () => {
    throw new TypeError('Network request failed');
  });
  const err = (await api('/geo/cities').catch((e: unknown) => e)) as ApiClientError;
  // Сырой TypeError проходил мимо всех веток обработки — то есть выглядел как «ничего не случилось».
  expect(err).toBeInstanceOf(ApiClientError);
  expect(err.code).toBe('network_error');
  expect(err.status).toBe(0);
});

it('HTML вместо JSON (captive portal) считается ОТСУТСТВИЕМ связи, а не успехом', async () => {
  mockFetch(async () => reply(200, '<html>Войдите в сеть отеля</html>'));
  const err = (await api('/geo/cities').catch((e: unknown) => e)) as ApiClientError;
  expect(err.code).toBe('network_error');

  jest.advanceTimersByTime(1000);
  expect(useConnectivity.getState().offline).toBe(true);
});

it('ошибка сервера — это НЕ «нет связи»: канал жив, новость другая', async () => {
  mockFetch(async () => reply(500, JSON.stringify({ error: 'boom', message: 'упал' })));
  const err = (await api('/geo/cities').catch((e: unknown) => e)) as ApiClientError;
  expect(err.status).toBe(500);
  expect(err.code).toBe('boom');

  jest.advanceTimersByTime(5000);
  expect(useConnectivity.getState().offline).toBe(false);
});

it('успешный ответ снимает плашку', async () => {
  mockFetch(async () => {
    throw new TypeError('Network request failed');
  });
  await api('/geo/cities').catch(() => undefined);
  jest.advanceTimersByTime(1000);
  expect(useConnectivity.getState().offline).toBe(true);

  mockFetch(async () => reply(200, '[]'));
  await api('/geo/cities');
  expect(useConnectivity.getState().offline).toBe(false);
  expect(useConnectivity.getState().recovered).toBe(true);
});


describe('модалка согласия на передачу за рубеж', () => {
  afterEach(() => setTransBorderConsentHandler(null));

  it('поднимается на `trans_border_consent_required`', async () => {
    const ask = jest.fn();
    setTransBorderConsentHandler(ask);
    mockFetch(async () =>
      reply(403, JSON.stringify({ error: 'trans_border_consent_required', message: 'm', status_code: 403 })),
    );
    await expect(api('/items')).rejects.toBeInstanceOf(ApiClientError);
    expect(ask).toHaveBeenCalledTimes(1);
  });

  it('НЕ поднимается на отказ фоновой регистрации пушей (волна 7, tester N5)', async () => {
    // Регистрация токена идёт на каждом старте: модалка поверх любого экрана, в том числе поверх
    // экрана согласий, была бы давлением, а не вопросом.
    const ask = jest.fn();
    setTransBorderConsentHandler(ask);
    mockFetch(async () =>
      reply(409, JSON.stringify({ error: 'push_consent_required', message: 'm', status_code: 409 })),
    );
    await expect(api('/push/register', { method: 'POST' })).rejects.toBeInstanceOf(ApiClientError);
    expect(ask).not.toHaveBeenCalled();
  });
});
