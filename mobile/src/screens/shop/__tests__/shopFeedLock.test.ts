/**
 * Замки по исходнику на «всё за флагом» (спек 08-ui-final: `SHOP_FEED`, по умолчанию выключен).
 * Этот jest компонентов не рендерит, поэтому приём тот же, что в `feed/__tests__/feedCard.test.ts`:
 * ассерты по тексту файлов.
 *
 * Что заперто:
 * - `FeedScreen` подключает ленту Shop ЛЕНИВЫМ require под `SHOP_FEED`, а не импортом: с
 *   выключенным флагом ветка `api/shop` → `store/shop` → колода товаров в рантайме не грузится;
 * - роуты `ShopProduct` / `ShopStore` регистрируются только под флагом;
 * - тексты экранов Shop без запрещённых слов и длинного тире (§0).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { SHOP_FEED } from '../../../lib/shopFeed';

const read = (rel: string): string => {
  const text = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const FEED = read('screens/feed/FeedScreen.tsx');
const ROOT_NAV = read('navigation/RootNavigator.tsx');

describe('флаг', () => {
  it('SHOP_FEED поднят (выкат 28.09)', () => {
    expect(SHOP_FEED).toBe(true);
  });
});

describe('FeedScreen', () => {
  it('не импортирует ленту Shop статически и не зовёт getShopFeed сам', () => {
    expect(FEED).not.toMatch(/from '\.\.\/shop\/ShopFeedScreen'/);
    expect(FEED).not.toMatch(/from '\.\.\/\.\.\/api\/shop'/);
    expect(FEED).not.toMatch(/getShopFeed/);
  });

  it('подключает ShopFeedScreen ленивым require строго под SHOP_FEED', () => {
    expect(FEED).toMatch(/const ShopFeedScreen[^=]*= SHOP_FEED\s*\?[\s\S]{0,200}require\('\.\.\/shop\/ShopFeedScreen'\)/);
    expect(FEED).toMatch(/:\s*null;/);
  });

  it('развилка стоит до прежней ленты и рендерит Shop только вне Даром и только при живом сервере', () => {
    // REL: сервер выключил Shop (404) — магазинные позиции живут прежней лентой Даром.
    expect(FEED).toMatch(/const shopLive = useShopLive\(\);/);
    expect(FEED).toMatch(
      /if \(ShopFeedScreen != null && shopLive && feedPosition !== 'free'\) return <ShopFeedScreen \/>;/,
    );
    expect(FEED).toMatch(/return <FreeFeedScreen \/>;/);
  });

  it('тултип диска стоит под флагом и серверным флагом hint_free_disc', () => {
    expect(FEED).toMatch(/if \(!shopLive \|\| !profileLoaded \|\| hintFreeDiscSeen/);
    expect(FEED).toMatch(/markHintSeen\('free_disc'\)/);
  });
});

describe('RootNavigator', () => {
  it('роуты товара и магазина только под флагом', () => {
    expect(ROOT_NAV).toMatch(/\{SHOP_FEED \? \(\s*<>\s*<Stack\.Screen\s+name="ShopProduct"[\s\S]*?<Stack\.Screen\s+name="ShopStore"[\s\S]*?<\/>\s*\) : null\}/);
  });
});

describe('тексты экранов Shop (§0)', () => {
  const files = [
    'screens/shop/ShopFeedScreen.tsx',
    'screens/shop/ShopProductScreen.tsx',
    'screens/shop/ShopStoreScreen.tsx',
    'components/shop/ShopAxisEditor.tsx',
    'components/shop/ShopSearchField.tsx',
    'components/shop/ShopSearchPanel.tsx',
    'components/shop/RefineChips.tsx',
    'components/shop/ShopDividerCard.tsx',
    'components/shop/ShopSearchEnd.tsx',
    'lib/shopSearch.ts',
    'components/shop/ShopEmptyState.tsx',
    'components/shop/HintTooltip.tsx',
    'components/shop/ShopSwipeDeck.tsx',
    'components/shop/ShopSwipeCard.tsx',
    'components/shop/ShopGridCard.tsx',
    'components/shop/UnseenBadge.tsx',
    'lib/shopScreen.ts',
  ];

  /** Комментарии в этом коде пишутся с длинным тире, как во всём проекте; запрет §0 — на копию,
   * которую видит человек. Проверяем код без комментариев: строки, JSX-текст, подписи. */
  const stripComments = (src: string): string =>
    src
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/^\s*\/\/.*$/gm, '')
      // Хвостовой `// …` после кода; `https://` внутри строки не задевается: перед ним не пробел.
      .replace(/\s\/\/[^\n]*$/gm, '');

  it.each(files)('%s: без «сосед», «рядом», «в твоём районе», «матч» и длинного тире', (rel) => {
    const code = stripComments(read(rel));
    expect(code).not.toMatch(/сосед/i);
    expect(code).not.toMatch(/\bрядом\b/i);
    expect(code).not.toMatch(/в твоём районе/i);
    expect(code).not.toMatch(/\bматч/i);
    expect(code).not.toContain('—');
  });

  it('кнопки «Открыть SWAP Даром» и «В магазин» графитом: зелёного варианта нет', () => {
    for (const rel of ['screens/shop/ShopFeedScreen.tsx', 'components/shop/ShopEmptyState.tsx', 'screens/shop/ShopProductScreen.tsx']) {
      expect(read(rel)).not.toMatch(/variant="give"/);
    }
  });

  it('пометка рекламы: одна строка 8,5 pt, без переноса', () => {
    const src = read('screens/shop/ShopProductScreen.tsx');
    expect(src).toMatch(/fontSize: 8\.5/);
    expect(src).toMatch(/opacity: 0\.55/);
    expect(src).toMatch(/<Text style=\{styles\.ad\} numberOfLines=\{1\}>/);
  });

  it('галерея товара: кадр целиком, поля — размытая копия кадра со своим ключом кэша (22.09)', () => {
    const src = read('screens/shop/ShopProductScreen.tsx');
    expect(src).toMatch(/const HERO_FILL_BLUR = 24;/);
    expect(src).toMatch(/source=\{\{ uri, cacheKey: blurCacheKey\(uri, HERO_FILL_BLUR\) \}\}[\s\S]{0,200}blurRadius=\{HERO_FILL_BLUR\}/);
    // Сам кадр — `contain` в почти квадратной галерее (0,92 ширины, как в макете): половины
    // брюк по колено больше нет, а контейнер не растёт под кадр — тело экрана остаётся на виду.
    expect(src).toMatch(/<Img\s+uri=\{uri\}\s+style=\{StyleSheet\.absoluteFill\}\s+contentFit="contain"/);
    expect(src).toMatch(/const HERO_RATIO = 0\.92;/);
    expect(src).toMatch(/Math\.round\(width \* HERO_RATIO\)/);
    expect(src).not.toMatch(/contentPosition="top"|heroRatio\(/);
  });

  it('уход к магазину — Linking.openURL, без шторки (D-0.22)', () => {
    const src = read('screens/shop/ShopProductScreen.tsx');
    expect(src).toMatch(/Linking\.openURL\(url\)/);
    expect(src).not.toMatch(/BottomSheetModal/);
  });
});
