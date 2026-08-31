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

const DAY = 24 * 60 * 60 * 1000;
const NOW = 1_800_000_000_000;

beforeEach(() => {
  secure.clear();
  tracked.length = 0;
  usePushPrimer.setState({ record: null, pending: null });
});

describe('decidePrimer — первый показ', () => {
  it('показывается один раз тому, кто ещё не отвечал', () => {
    expect(decidePrimer(EMPTY_RECORD, 'first_item', { permission: 'undetermined', now: NOW })).toBe(true);
    expect(decidePrimer(EMPTY_RECORD, 'first_request', { permission: 'undetermined', now: NOW })).toBe(true);
  });

  it('кто наступил на оба триггера — видит праймер один раз', () => {
    const afterFirst: PrimerRecord = { outcome: 'postponed', shownCount: 1, lastShownAt: NOW };
    expect(decidePrimer(afterFirst, 'first_request', { permission: 'undetermined', now: NOW })).toBe(false);
  });

  it('не показывается тому, у кого разрешение ОС уже есть', () => {
    // Иначе шторка обещает спросить у того, кто уже разрешил, и выглядит поломкой.
    //
    // ⚠️ До объединения согласий (D-129, владелец 31.08) это же условие было ЖИВЫМ БАГОМ: на
    // Android до 13-й версии разрешение выдаётся автоматически, `permission` там `granted` с
    // первой секунды, и шторка не выходила НИКОГДА — а второе условие, согласие, не собирал
    // никто. Верным оно стало ровно потому, что второго условия больше нет.
    expect(
      decidePrimer(EMPTY_RECORD, 'first_item', { permission: 'granted', now: NOW }),
    ).toBe(false);
  });

  it('не показывается, когда ОС больше не покажет диалог', () => {
    // Android после двух отказов и iOS после единственного «Не разрешать» диалог не показывают.
    // Шторка тут ничего не изменит — помочь может только переход в системные настройки.
    expect(decidePrimer(EMPTY_RECORD, 'first_item', { permission: 'denied', now: NOW })).toBe(false);
  });
});

// `primerNeed` УДАЛЁН вместе с отдельным согласием (D-129, владелец 31.08): условий для рабочих
// уведомлений осталось одно — разрешение ОС, — и разбирать «чего не хватает» больше нечего. Его
// четыре случая жили ровно затем, чтобы различать «разрешение есть, согласия нет»; такого
// состояния теперь не бывает, согласие берётся на регистрации у всех.

describe('decidePrimer — «не сейчас» не терминал', () => {
  it('второй шанс возможен, но только при живой сделке и не раньше 30 дней', () => {
    const postponed: PrimerRecord = { outcome: 'postponed', shownCount: 1, lastShownAt: NOW };
    const ctx = (over: Partial<Parameters<typeof decidePrimer>[2]>) => ({
      permission: 'undetermined' as const,
      now: NOW + 31 * DAY,
      hasLiveDeal: true,
      ...over,
    });
    expect(decidePrimer(postponed, 'second_chance', ctx({}))).toBe(true);
    expect(decidePrimer(postponed, 'second_chance', ctx({ hasLiveDeal: false }))).toBe(false);
    expect(decidePrimer(postponed, 'second_chance', ctx({ now: NOW + 29 * DAY }))).toBe(false);
  });

  it('второй шанс не предлагается тому, кто уже дал ответ ОС', () => {
    const granted: PrimerRecord = { outcome: 'granted', shownCount: 1, lastShownAt: NOW };
    const denied: PrimerRecord = { outcome: 'denied_os', shownCount: 1, lastShownAt: NOW };
    const ctx = { permission: 'undetermined' as const, now: NOW + 90 * DAY, hasLiveDeal: true };
    expect(decidePrimer(granted, 'second_chance', ctx)).toBe(false);
    expect(decidePrimer(denied, 'second_chance', ctx)).toBe(false);
  });

  it('второй шанс не предлагается тому, кто вообще не видел праймера', () => {
    expect(
      decidePrimer(EMPTY_RECORD, 'second_chance', {
        permission: 'undetermined',
        now: NOW,
        hasLiveDeal: true,
      }),
    ).toBe(false);
  });

  it('больше двух показов за жизнь не бывает', () => {
    const twice: PrimerRecord = { outcome: 'postponed', shownCount: 2, lastShownAt: NOW - 90 * DAY };
    expect(
      decidePrimer(twice, 'second_chance', {
        permission: 'undetermined',
        now: NOW,
        hasLiveDeal: true,
      }),
    ).toBe(false);
  });
});

describe('стор', () => {
  it('до чтения диска молчит — единственная попытка не тратится наугад', async () => {
    expect(usePushPrimer.getState().consider('first_item', 'giver', { permission: 'undetermined', now: NOW })).toBe(false);
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().consider('first_item', 'giver', { permission: 'undetermined', now: NOW })).toBe(true);
    expect(usePushPrimer.getState().pending).toEqual({
      trigger: 'first_item',
      role: 'giver',
      source: 'auto',
    });
  });

  it('счётчик показов пишется на показе, ИСХОД — только по исходу', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().consider('first_request', 'taker', { permission: 'undetermined', now: NOW });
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
    usePushPrimer.getState().consider('first_item', 'giver', { permission: 'undetermined', now: NOW });
    usePushPrimer.getState().markShown();
    usePushPrimer.getState().markOutcome('granted');

    expect([...secure.keys()]).toEqual(['push_primer_v2']);
    // Старый ключ переиспользовать нельзя: им помечена вся база при нулевом эффекте.
    expect(secure.has('push_primer_shown')).toBe(false);

    usePushPrimer.setState({ record: null, pending: null });
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().record?.outcome).toBe('granted');
    expect(usePushPrimer.getState().consider('first_request', 'taker', { permission: 'undetermined', now: NOW })).toBe(false);
  });

  it('показ эмитит знаменатель для grant-rate', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().consider('first_item', 'giver', { permission: 'undetermined', now: NOW });
    usePushPrimer.getState().markShown();
    expect(tracked).toEqual([
      { type: 'client:push_primer_shown', props: { trigger: 'first_item' } },
    ]);
  });

  it('повреждённая запись читается как «ещё не показывали»', async () => {
    secure.set('push_primer_v2', '{не json');
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().record).toEqual(EMPTY_RECORD);
  });

  it('второй показ не запрашивается, пока висит первый', async () => {
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().consider('first_item', 'giver', { permission: 'undetermined', now: NOW })).toBe(true);
    expect(usePushPrimer.getState().consider('first_request', 'taker', { permission: 'undetermined', now: NOW })).toBe(false);
  });
});

describe('demand — тап по плашке над лентой', () => {
  it('выходит мимо политики показов: лимита, паузы и терминального исхода', async () => {
    // Ровно ради этого плашка и строилась. Исход терминальный и лимит показов выбран — авто-
    // праймер к этому человеку не придёт больше никогда. А разрешения ОС у него нет (выдал
    // когда-то и снял в настройках; Android при этом ещё разрешает спросить), то есть
    // уведомления не работают, и починить их без плашки нечем.
    //
    // Сценарий из прежней редакции — «терминальный `granted` И НЕТ СОГЛАСИЯ» — исчез вместе с
    // отдельным согласием: при выданном разрешении ОС включать больше нечего.
    secure.set(
      'push_primer_v2',
      JSON.stringify({ outcome: 'granted', shownCount: 2, lastShownAt: NOW }),
    );
    await usePushPrimer.getState().hydrate();

    expect(
      usePushPrimer.getState().consider('first_item', 'giver', {
        permission: 'undetermined',
        now: NOW,
      }),
    ).toBe(false);
    expect(usePushPrimer.getState().demand('taker', { permission: 'undetermined' })).toBe(true);
    expect(usePushPrimer.getState().pending).toEqual({
      trigger: 'banner',
      role: 'taker',
      source: 'user',
    });
  });

  it('ничего не пишет на диск: ни показ, ни исход', async () => {
    await usePushPrimer.getState().hydrate();
    usePushPrimer.getState().demand('taker', { permission: 'undetermined' });
    usePushPrimer.getState().markShown();
    usePushPrimer.getState().markOutcome('postponed');

    // Три тапа по плашке не имеют права сжечь лимит авто-показов, а закрытие шторки свайпом —
    // записать «postponed» тому, кто вообще-то пытался включить.
    expect(usePushPrimer.getState().record).toEqual(EMPTY_RECORD);
    expect(usePushPrimer.getState().pending).toBeNull();
    // В телеметрию показ при этом попадает: знаменатель grant-rate обязан считать ВСЕ показы.
    expect(tracked).toEqual([{ type: 'client:push_primer_shown', props: { trigger: 'banner' } }]);
  });

  it('не выходит, когда всё включено, и когда ОС диалог больше не покажет', async () => {
    await usePushPrimer.getState().hydrate();
    expect(usePushPrimer.getState().demand('taker', { permission: 'granted' })).toBe(
      false,
    );
    // `denied`: системный диалог ОС больше не покажет, шторка тут бессильна. Помогут только
    // системные настройки — туда его и ведёт плашка.
    expect(usePushPrimer.getState().demand('taker', { permission: 'denied' })).toBe(
      false,
    );
    expect(usePushPrimer.getState().pending).toBeNull();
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
