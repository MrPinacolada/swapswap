/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока читают
   состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Решение «показывать плашку „Вышла новая версия“ или нет».
 *
 * Ошибиться можно в обе стороны, и обе дорогие: промолчать (человек сидит на сборке, отрезанной
 * от OTA, и узнать об этом ему неоткуда) или показать «обновись» на свежей сборке — доверие к
 * плашке умирает с первого раза, а закрыть её нельзя.
 *
 * После 2026-08-31 у решения появилась вторая платформа и исчезли оба прежних гейта (только
 * Android, только APK-канал) — тест держит именно это: iOS теперь тоже показывает плашку, а
 * магазинная установка больше не молчит.
 */
let osName = 'android';
let runtime: string | null = '0.1.0';
let lastPath: string | null = null;
let response: unknown = null;
let apiThrows = false;
const opened: string[] = [];
let marketFails = false;

jest.mock('react-native', () => ({
  get Platform() {
    return { OS: osName };
  },
  Linking: {
    openURL: (url: string) => {
      if (marketFails && url.startsWith('market://')) return Promise.reject(new Error('no play'));
      opened.push(url);
      return Promise.resolve(true);
    },
  },
}));

jest.mock('expo-updates', () => ({
  __esModule: true,
  get runtimeVersion() {
    return runtime;
  },
}));

jest.mock('../../api/client', () => ({
  __esModule: true,
  api: (path: string) => {
    lastPath = path;
    if (apiThrows) return Promise.reject(new Error('network'));
    return Promise.resolve(response);
  },
}));

import {
  checkAppUpdate,
  checkUpdateWall,
  decideUpdate,
  decideWall,
  openStore,
  STORE_URL,
  wallFromStored,
  wallStoreUrl,
} from '../appUpdate';

beforeEach(() => {
  osName = 'android';
  runtime = '0.1.0';
  lastPath = null;
  response = { latest: '0.1.1', url: 'https://store.example/app' };
  apiThrows = false;
  opened.length = 0;
  marketFails = false;
});

describe('checkAppUpdate — показывать или нет', () => {
  it('показывает на Android, когда версия в магазине новее установленной', async () => {
    const upd = await checkAppUpdate();
    expect(upd).toEqual({ latest: '0.1.1', url: 'https://store.example/app' });
    expect(lastPath).toBe('/app/version?platform=android');
  });

  it('показывает на iOS — там автообновления ждать можно бесконечно', async () => {
    // Прежняя версия отсекала iOS первой же строкой: плашка существовала ради APK.
    osName = 'ios';
    const upd = await checkAppUpdate();
    expect(upd).toEqual({ latest: '0.1.1', url: 'https://store.example/app' });
    expect(lastPath).toBe('/app/version?platform=ios');
  });

  it('молчит на равной и более новой установленной версии', async () => {
    response = { latest: '0.1.0', url: 'https://store.example/app' };
    expect(await checkAppUpdate()).toBeNull();
    response = { latest: '0.0.9', url: 'https://store.example/app' };
    expect(await checkAppUpdate()).toBeNull();
  });

  it('пустая версия с бэка гасит плашку у всех разом (единственный выключатель)', async () => {
    response = { latest: '', url: '' };
    expect(await checkAppUpdate()).toBeNull();
    osName = 'ios';
    expect(await checkAppUpdate()).toBeNull();
  });

  it('молчит без runtimeVersion — дев-клиент и Expo Go сравнивать не с чем', async () => {
    runtime = null;
    expect(await checkAppUpdate()).toBeNull();
    expect(lastPath).toBeNull(); // и в сеть за этим не ходит
  });

  it('молчит, если ручка не ответила (сеть, 404 у старого бэка, 500)', async () => {
    apiThrows = true;
    expect(await checkAppUpdate()).toBeNull();
  });

  it('не показывает плашку там, где обновлять нечего (web/desktop)', async () => {
    osName = 'web';
    expect(await checkAppUpdate()).toBeNull();
    expect(lastPath).toBeNull();
  });
});

describe('decideUpdate — ссылка', () => {
  it('пустой url с бэка плашку не гасит: ведём в магазин по умолчанию', () => {
    // Выключатель ровно один — версия. Иначе полупустая настройка на проде превращалась бы в
    // «кнопка есть, ведёт в никуда».
    expect(decideUpdate('0.1.0', 'android', { latest: '0.1.1', url: '' })).toEqual({
      latest: '0.1.1',
      url: STORE_URL.android,
    });
    expect(decideUpdate('0.1.0', 'ios', { latest: '0.1.1' })).toEqual({
      latest: '0.1.1',
      url: STORE_URL.ios,
    });
  });

  it('ссылки по умолчанию — карточки ru.swap.app в обоих магазинах', () => {
    expect(STORE_URL.android).toBe('https://play.google.com/store/apps/details?id=ru.swap.app');
    expect(STORE_URL.ios).toBe('https://apps.apple.com/app/id6793574252');
  });

  it('пустой ответ ручки трактуется как «обновления нет»', () => {
    expect(decideUpdate('0.1.0', 'android', null)).toBeNull();
    expect(decideUpdate('0.1.0', 'android', {})).toBeNull();
  });
});

describe('openStore', () => {
  it('на Android сначала пробует market:// — карточка открывается в самом Play', async () => {
    await openStore('https://store.example/app');
    expect(opened).toEqual(['market://details?id=ru.swap.app']);
  });

  it('без Play уходит на веб-ссылку, а не оставляет кнопку мёртвой', async () => {
    marketFails = true;
    await openStore('https://store.example/app');
    expect(opened).toEqual(['https://store.example/app']);
  });

  it('на iOS открывает ссылку как есть', async () => {
    osName = 'ios';
    await openStore('https://apps.apple.com/app/id6793574252');
    expect(opened).toEqual(['https://apps.apple.com/app/id6793574252']);
  });
});


// ── SWAP 2.0, волна 0 (§1.3): стена обновления ──────────────────────────────────────────────

describe('стена обновления', () => {
  it('стоит только у сборок ниже стены, и стена не новее latest', () => {
    expect(decideWall('0.1.4', { latest: '2.0.0', min_supported: '2.0.0' })).toBe('2.0.0');
    expect(decideWall('2.0.0', { latest: '2.0.0', min_supported: '2.0.0' })).toBeNull();
    expect(decideWall('2.1.0', { latest: '2.1.0', min_supported: '2.0.0' })).toBeNull();
    // опечатка в env: стена новее latest — заперла бы и обновившихся
    expect(decideWall('2.0.0', { latest: '2.0.0', min_supported: '2.0.1' })).toBeNull();
    // пусто / нет latest / дев-режим без версии — стены нет
    expect(decideWall('0.1.4', { latest: '2.0.0', min_supported: '' })).toBeNull();
    expect(decideWall('0.1.4', { latest: '', min_supported: '2.0.0' })).toBeNull();
    expect(decideWall(null, { latest: '2.0.0', min_supported: '2.0.0' })).toBeNull();
    // старый бэк без поля — стены нет
    expect(decideWall('0.1.4', { latest: '0.1.4' })).toBeNull();
  });

  it('без сети держится по сохранённому ответу, а новую сборку не запирает', () => {
    expect(wallFromStored('0.1.3', '2.0.0')).toBe(true);
    expect(wallFromStored('2.0.0', '2.0.0')).toBe(false);
    expect(wallFromStored('0.1.3', null)).toBe(false);
    expect(wallFromStored(null, '2.0.0')).toBe(false);
  });

  it('сеть упала — undefined (держим известное), пустая стена — null (снять)', async () => {
    runtime = '0.1.3';
    response = { latest: '2.0.0', url: 'https://evil.example', min_supported: '2.0.0' };
    expect(await checkUpdateWall()).toBe('2.0.0');
    response = { latest: '2.0.0', url: '', min_supported: '' };
    expect(await checkUpdateWall()).toBeNull();
    apiThrows = true;
    expect(await checkUpdateWall()).toBeUndefined();
  });

  it('кнопка стены ведёт только в константу магазина, не по ссылке из ответа', () => {
    osName = 'ios';
    expect(wallStoreUrl()).toBe(STORE_URL.ios);
    osName = 'android';
    expect(wallStoreUrl()).toBe(STORE_URL.android);
    osName = 'web';
    expect(wallStoreUrl()).toBeNull();
  });
});
