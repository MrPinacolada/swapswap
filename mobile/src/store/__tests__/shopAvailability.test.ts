/**
 * REL (план ленты 25.09): OTA с поднятым `SHOP_FEED_RELEASE` на бэке с выключенным
 * `SHOP_FEED_ENABLED`. Раньше Kids вела в экран Shop, где 404 и вечное «Повторить». Теперь 404
 * `not_found` от `/shop/*` переводит приложение на ленту Даром (позиция не трогается), а сбой
 * сети — нет. Проверяем стор и развилку лент.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

jest.mock('react-native', () => ({
  AppState: { addEventListener: () => ({ remove: () => undefined }) },
}));

/* eslint-disable import/first -- `jest.mock` поднимается выше импортов. */
import { isShopFeedOffError } from '../../lib/shopFeed';
import { reportShopResponse, useShopAvailability } from '../shopAvailability';
/* eslint-enable import/first */

const err = (status: number, code?: string) => Object.assign(new Error('x'), { status, code });

beforeEach(() => useShopAvailability.setState({ serverOff: false }));

describe('isShopFeedOffError', () => {
  it('404 not_found — Shop выключен на сервере', () => {
    expect(isShopFeedOffError(err(404, 'not_found'))).toBe(true);
    expect(isShopFeedOffError(err(404))).toBe(true);
  });

  it('сеть, таймаут, 5xx, чужой 404 — не выключение, а сбой', () => {
    expect(isShopFeedOffError(err(0, 'network_error'))).toBe(false);
    expect(isShopFeedOffError(err(0, 'timeout'))).toBe(false);
    expect(isShopFeedOffError(err(503, 'unavailable'))).toBe(false);
    expect(isShopFeedOffError(err(404, 'product_not_found'))).toBe(false);
    expect(isShopFeedOffError(new TypeError('parse'))).toBe(false);
    expect(isShopFeedOffError(null)).toBe(false);
  });
});

describe('reportShopResponse', () => {
  it('404 от колоды → serverOff, ответ → снова живой', () => {
    reportShopResponse(err(404, 'not_found'));
    expect(useShopAvailability.getState().serverOff).toBe(true);
    reportShopResponse(null);
    expect(useShopAvailability.getState().serverOff).toBe(false);
  });

  it('сбой сети Shop не выключает: там честный экран ошибки с «Повторить»', () => {
    reportShopResponse(err(0, 'network_error'));
    expect(useShopAvailability.getState().serverOff).toBe(false);
  });

  it('уже выключенный Shop сбой сети обратно не включает', () => {
    reportShopResponse(err(404, 'not_found'));
    reportShopResponse(err(0, 'network_error'));
    expect(useShopAvailability.getState().serverOff).toBe(true);
  });
});

describe('проводка', () => {
  const src = (rel: string): string => readFileSync(join(__dirname, '..', '..', rel), 'utf8');

  it('экран Shop сообщает о каждом ответе первой страницы; пробник без показов и журнала', () => {
    const shop = src('screens/shop/ShopFeedScreen.tsx');
    expect(shop).toMatch(/\.then\(\(page\) => \{\s*if \(seq !== loadSeq\.current\) return;\s*reportShopResponse\(null\);/);
    expect(shop).toMatch(/\.catch\(\(e: unknown\) => \{[\s\S]{0,400}reportShopResponse\(e\);/);
    expect(shop).toMatch(/installShopProbe\(\(\) => getShopFilters\('main'\)\)/);
  });

  it('стор доступности сам api/shop не тянет (ветка Shop без флага не грузится)', () => {
    expect(src('store/shopAvailability.ts')).not.toMatch(/from '\.\.\/api\/shop'/);
  });

  it('с выключенным Shop лента Даром без чипа и с прежней шапкой, бар с диском', () => {
    const feed = src('screens/feed/FeedScreen.tsx');
    expect(feed).toMatch(/const header = feedHeader\(feedPosition, shopLive\)/);
    expect(feed).toMatch(/const kidsFeed = shopLive \? kidsChip : kids;/);
    expect(src('navigation/TabNavigatorClassic.tsx')).toMatch(/barLayout\(feedPosition, shopLive,/);
  });
});
