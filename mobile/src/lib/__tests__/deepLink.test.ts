/**
 * D-175, tg-autopost §6.2: разбор `swap://`-ссылок, срок отложенной ссылки (3 дня), когда вести
 * и когда показывать запасной образ новой пользовательнице.
 */
import {
  PENDING_LINK_TTL_MS,
  canRouteNow,
  decideArrival,
  decodePendingLink,
  deepLinkLookOnTop,
  encodePendingLink,
  parseDeepLink,
  replayHoldsFullScreen,
} from '../deepLink';

describe('parseDeepLink', () => {
  it('образ по public_id', () => {
    expect(parseDeepLink('swap://look/Ab3dE6gH9k')).toEqual({ kind: 'look', publicId: 'Ab3dE6gH9k' });
  });

  it('терпит регистр схемы и хоста, хвостовой слэш, query и якорь', () => {
    expect(parseDeepLink('SWAP://Look/Ab3dE6gH9k/?utm_source=telegram#x')).toEqual({
      kind: 'look',
      publicId: 'Ab3dE6gH9k',
    });
    expect(parseDeepLink('  swap://look/Ab3dE6gH9k  ')).toEqual({ kind: 'look', publicId: 'Ab3dE6gH9k' });
    expect(parseDeepLink('swap:///look/Ab3dE6gH9k')).toEqual({ kind: 'look', publicId: 'Ab3dE6gH9k' });
  });

  it('лента Даром', () => {
    expect(parseDeepLink('swap://darom')).toEqual({ kind: 'darom' });
    expect(parseDeepLink('swap://darom/')).toEqual({ kind: 'darom' });
    expect(parseDeepLink('swap://darom?utm_source=telegram')).toEqual({ kind: 'darom' });
  });

  it.each([
    [null],
    [undefined],
    [''],
    ['swap://'],
    ['swap://look'],
    ['swap://look/'],
    ['swap://look/a/b'],
    ['swap://look/../../etc'],
    ['swap://look/id%20with%20space'],
    ['swap://look/%E0%A4%A'],
    ['swap://look/abc'], // короче минимума
    ['swap://darom/extra'],
    ['swap://feed'],
    ['https://swapswap.ru/open?look=Ab3dE6gH9k'],
    ['exp+swap://expo-development-client/?url=http%3A%2F%2F192.168.0.2%3A8081'],
    ['myswap://look/Ab3dE6gH9k'],
  ])('не наше: %p', (url) => {
    expect(parseDeepLink(url as string | null | undefined)).toBeNull();
  });
});

describe('отложенная ссылка', () => {
  const t0 = 1_760_000_000_000;
  const look = { kind: 'look' as const, publicId: 'Ab3dE6gH9k' };

  it('туда и обратно, с источником', () => {
    expect(decodePendingLink(encodePendingLink(look, 'link', t0), t0 + 1000)).toEqual({
      link: look,
      source: 'link',
      savedAt: t0,
    });
    expect(decodePendingLink(encodePendingLink({ kind: 'darom' }, 'deferred', t0), t0)).toEqual({
      link: { kind: 'darom' },
      source: 'deferred',
      savedAt: t0,
    });
  });

  it('живёт ровно 3 дня', () => {
    const raw = encodePendingLink(look, 'link', t0);
    expect(PENDING_LINK_TTL_MS).toBe(3 * 24 * 3600 * 1000);
    expect(decodePendingLink(raw, t0 + PENDING_LINK_TTL_MS)).not.toBeNull();
    expect(decodePendingLink(raw, t0 + PENDING_LINK_TTL_MS + 1)).toBeNull();
  });

  it('время из будущего — порча', () => {
    expect(decodePendingLink(encodePendingLink(look, 'link', t0), t0 - 1)).toBeNull();
  });

  it.each([
    [null],
    [''],
    ['{'],
    ['"str"'],
    ['{"v":2,"link":{"kind":"darom"},"source":"link","savedAt":1}'],
    ['{"v":1,"link":{"kind":"darom"},"source":"link"}'],
    ['{"v":1,"link":{"kind":"look","publicId":"../x"},"source":"link","savedAt":1}'],
    ['{"v":1,"link":{"kind":"feed"},"source":"link","savedAt":1}'],
  ])('битая запись: %p', (raw) => {
    expect(decodePendingLink(raw as string | null, 1000)).toBeNull();
  });

  it('незнакомый источник читается как ссылка', () => {
    const raw = JSON.stringify({ v: 1, link: { kind: 'darom' }, source: 'x', savedAt: t0 });
    expect(decodePendingLink(raw, t0)?.source).toBe('link');
  });
});

describe('canRouteNow', () => {
  const open = {
    navigatorReady: true,
    signedIn: true,
    hydrated: true,
    consentRequired: false,
    rootRoute: 'Tabs',
  };

  it('вошла и в приложении — ведём, в том числе поверх товара', () => {
    expect(canRouteNow(open)).toBe(true);
    expect(canRouteNow({ ...open, rootRoute: 'ShopProduct' })).toBe(true);
  });

  it.each([
    [{ navigatorReady: false }],
    [{ signedIn: false }],
    [{ hydrated: false }],
    [{ consentRequired: true }],
    [{ rootRoute: undefined }],
    [{ rootRoute: 'Splash' }],
    [{ rootRoute: 'Phone' }],
    [{ rootRoute: 'Code' }],
    [{ rootRoute: 'ConsentGate' }],
    [{ rootRoute: 'Onboarding' }],
  ])('ждём: %p', (patch) => {
    expect(canRouteNow({ ...open, ...patch })).toBe(false);
  });
});

describe('decideArrival (запасной показ §6.2 п. 4)', () => {
  const base = {
    deviceDone: false,
    hasPending: false,
    isNewUser: false,
    profileLoaded: true,
    accountNew: false,
  };

  it('только что зарегистрировалась — показываем, не дожидаясь профиля', () => {
    expect(decideArrival({ ...base, isNewUser: true, profileLoaded: false })).toBe('run');
  });

  it('аккаунт моложе суток (вход на другом устройстве) — показываем', () => {
    expect(decideArrival({ ...base, accountNew: true })).toBe('run');
  });

  it('старый аккаунт — нет', () => {
    expect(decideArrival(base)).toBe('skip');
  });

  it('профиль ещё не ответил — ждём', () => {
    expect(decideArrival({ ...base, profileLoaded: false })).toBe('wait');
  });

  it('один раз на устройстве', () => {
    expect(decideArrival({ ...base, isNewUser: true, deviceDone: true })).toBe('skip');
    expect(decideArrival({ ...base, accountNew: true, deviceDone: true })).toBe('skip');
  });

  it('есть ссылка — догадка не нужна', () => {
    expect(decideArrival({ ...base, isNewUser: true, hasPending: true })).toBe('skip');
  });
});

describe('replayHoldsFullScreen — чужие всплывашки ждут, пока ссылка откроется', () => {
  it('гейт открыт и есть отложенная ссылка — держим', () => {
    expect(replayHoldsFullScreen({ gateOpen: true, hasPending: true, arrival: 'skip' })).toBe(true);
  });

  it('гейт открыт и положен запасной показ (deferred / latest) — держим', () => {
    expect(replayHoldsFullScreen({ gateOpen: true, hasPending: false, arrival: 'run' })).toBe(true);
  });

  it('гейт закрыт — не держим: ссылка лежит на диске до 3 дней, всплывашки ждать её не обязаны', () => {
    expect(replayHoldsFullScreen({ gateOpen: false, hasPending: true, arrival: 'run' })).toBe(false);
  });

  it('открывать нечего — не держим', () => {
    expect(replayHoldsFullScreen({ gateOpen: true, hasPending: false, arrival: 'skip' })).toBe(false);
    expect(replayHoldsFullScreen({ gateOpen: true, hasPending: false, arrival: 'wait' })).toBe(false);
  });
});

describe('deepLinkLookOnTop — образ из ссылки наверху', () => {
  it('ShopLook с publicId наверху — да, при любом источнике', () => {
    expect(deepLinkLookOnTop({ name: 'ShopLook', params: { publicId: 'Ab3dE6gH9k', source: 'latest' } })).toBe(true);
    expect(deepLinkLookOnTop({ name: 'ShopLook', params: { publicId: 'Ab3dE6gH9k' } })).toBe(true);
  });

  it('образ из пуша (без publicId) не держит', () => {
    expect(deepLinkLookOnTop({ name: 'ShopLook' })).toBe(false);
    expect(deepLinkLookOnTop({ name: 'ShopLook', params: {} })).toBe(false);
    expect(deepLinkLookOnTop({ name: 'ShopLook', params: { publicId: '' } })).toBe(false);
  });

  it('ушла с образа (в товар, в табы) — место свободно', () => {
    expect(deepLinkLookOnTop({ name: 'ShopProduct', params: { publicId: 'Ab3dE6gH9k' } })).toBe(false);
    expect(deepLinkLookOnTop({ name: 'Tabs' })).toBe(false);
    expect(deepLinkLookOnTop(undefined)).toBe(false);
    expect(deepLinkLookOnTop(null)).toBe(false);
  });
});
