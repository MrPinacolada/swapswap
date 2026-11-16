/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока
   читают состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ.
   Правило здесь неприменимо по устройству jest, а не по нашей неаккуратности. */
/**
 * Машина праймера уведомлений.
 *
 * Регрессия на живую ошибку: прежний праймер ставил флаг «показан» ДО показа и независимо от
 * исхода, поэтому вся действующая база помечена как отработавшая при нулевом эффекте
 * (`POST_NOTIFICATIONS` был вырезан из манифеста, диалог не появлялся вовсе). Ключ поэтому новый,
 * а счётчик показов и ИСХОД — разные вещи, и тест держит именно эту границу.
 */
const secure = new Map<string, string>();
const tracked: { type: string; props?: Record<string, unknown> }[] = [];

jest.mock('expo-secure-store', () => ({
  __esModule: true,
  getItemAsync: (k: string) => Promise.resolve(secure.get(k) ?? null),
  setItemAsync: (k: string, v: string) => {
    secure.set(k, v);
    return Promise.resolve();
  },
  deleteItemAsync: (k: string) => {
    secure.delete(k);
    return Promise.resolve();
  },
}));

jest.mock('../../lib/telemetry', () => ({
  __esModule: true,
  track: (type: string, props?: Record<string, unknown>) => {
    tracked.push({ type, props });
  },
}));

import { decidePrimer, EMPTY_RECORD, usePushPrimer, type PrimerRecord } from '../push';

const NOW = 1_800_000_000_000;
const ASK = { permission: 'undetermined' as const };

beforeEach(() => {
  secure.clear();
  tracked.length = 0;
  usePushPrimer.setState({ record: null, pending: null });
});

describe('decidePrimer', () => {
  it('показывается один раз тому, кто ещё не отвечал', () => {
    expect(decidePrimer(EMPTY_RECORD, ASK)).toBe(true);
  });

  it('кто наступил на оба триггера (примерка входа и коллаж) — видит праймер один раз', () => {
    const afterFirst: PrimerRecord = { outcome: 'postponed', shownCount: 1, lastShownAt: NOW };
    expect(decidePrimer(afterFirst, ASK)).toBe(false);
  });

  it('после «Нравится» шторка приходит и тому, кто отложил её на ожидании примерки, но один раз', () => {
    // SPEC-0-1, 4.7: там просили пуш о примерке, здесь утренний возврат.
    const postponed: PrimerRecord = { outcome: 'postponed', shownCount: 1, lastShownAt: NOW };
    expect(decidePrimer(postponed, ASK, 'today_first_like')).toBe(true);
    expect(decidePrimer({ ...postponed, shownCount: 2, likeShown: true }, ASK, 'today_first_like')).toBe(false);
    // Согласие или отказ в системном диалоге закрывают и её.
    expect(decidePrimer({ ...postponed, outcome: 'denied_os' }, ASK, 'today_first_like')).toBe(false);
    expect(decidePrimer({ ...postponed, outcome: 'granted' }, ASK, 'today_first_like')).toBe(false);
    // Остальные поводы после неё по-прежнему молчат.
    expect(decidePrimer({ ...postponed, likeShown: true }, ASK, 'mood_build')).toBe(false);
  });

  it('не показывается тому, у кого разрешение ОС уже есть', () => {
    // Иначе шторка обещает спросить у того, кто уже разрешил, и выглядит поломкой.
    //
    // ⚠️ До объединения согласий (D-129, владелец 31.08) это же условие было ЖИВЫМ БАГОМ: на
    // Android до 13-й версии разрешение выдаётся автоматически, `permission` там `granted` с
    // первой секунды, и шторка не выходила НИКОГДА — а второе условие, согласие, не собирал
    // никто. Верным оно стало ровно потому, что второго условия больше нет.
    expect(decidePrimer(EMPTY_RECORD, { permission: 'granted' })).toBe(false);
  });

  it('не показывается, когда ОС больше не покажет диалог', () => {
    // Android после двух отказов и iOS после единственного «Не разрешать» диалог не показывают.
    // Шторка тут ничего не изменит — помочь может только переход в системные настройки.
    expect(decidePrimer(EMPTY_RECORD, { permission: 'denied' })).toBe(false);
  });

  it('терминальный исход не переигрывается', () => {
    const granted: PrimerRecord = { outcome: 'granted', shownCount: 0, lastShownAt: 0 };
    const denied: PrimerRecord = { outcome: 'denied_os', shownCount: 0, lastShownAt: 0 };
    expect(decidePrimer(granted, ASK)).toBe(false);
    expect(decidePrimer(denied, ASK)).toBe(false);
  });
});

describe('стор', () => {
  it('до чтения диска молчит — единственная попытка не тратится наугад', async () => {
    expect(usePushPrimer.getState().consider('onboarding_wait', ASK)).toBe(false);
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().consider('onboarding_wait', ASK)).toBe(true);
    expect(usePushPrimer.getState().pending).toEqual({ trigger: 'onboarding_wait' });
  });

  it('счётчик показов пишется на показе, ИСХОД — только по исходу', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().consider('mood_build', ASK);
    usePushPrimer.getState().markShown();

    // Ровно та граница, на которой сломался старый праймер: показ посчитан, ответа ещё нет.
    expect(usePushPrimer.getState().record?.shownCount).toBe(1);
    expect(usePushPrimer.getState().record?.outcome).toBeNull();

    usePushPrimer.getState().markOutcome('postponed');
    expect(usePushPrimer.getState().record?.outcome).toBe('postponed');
    expect(usePushPrimer.getState().pending).toBeNull();
  });

  it('состояние переживает перезапуск и ключ — новый', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().consider('onboarding_wait', ASK);
    usePushPrimer.getState().markShown();
    usePushPrimer.getState().markOutcome('granted');

    expect([...secure.keys()]).toEqual(['push_primer_v2']);
    // Старый ключ переиспользовать нельзя: им помечена вся база при нулевом эффекте.
    expect(secure.has('push_primer_shown')).toBe(false);

    usePushPrimer.setState({ record: null, pending: null });
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().record?.outcome).toBe('granted');
    expect(usePushPrimer.getState().consider('mood_build', ASK)).toBe(false);
  });

  it('показ эмитит знаменатель для grant-rate', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().consider('mood_build', ASK);
    usePushPrimer.getState().markShown();
    expect(tracked).toEqual([{ type: 'client:push_primer_shown', props: { trigger: 'mood_build' } }]);
  });

  it('повреждённая запись читается как «ещё не показывали»', async () => {
    secure.set('push_primer_v2', '{не json');
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().record).toEqual(EMPTY_RECORD);
  });

  it('второй показ не запрашивается, пока висит первый', async () => {
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().consider('onboarding_wait', ASK)).toBe(true);
    expect(usePushPrimer.getState().consider('mood_build', ASK)).toBe(false);
  });
});

describe('уборка за прежним праймером', () => {
  it('мёртвый ключ push_primer_shown стирается при первом чтении', async () => {
    secure.set('push_primer_shown', '1');
    await usePushPrimer.getState().hydrate();
    // Он врёт про всю базу («показан» при нулевом эффекте) и никем не читается — но оставленный
    // в хранилище рано или поздно кого-нибудь собьёт с толку.
    expect(secure.has('push_primer_shown')).toBe(false);
  });
});
