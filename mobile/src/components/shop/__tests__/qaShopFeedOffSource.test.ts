/**
 * QA sign-off ветки shop-feed, линия «Мобилка», п.2 и п.7: замки по ИСХОДНИКУ (jest компонентов
 * не рендерит, приём `shopFeedLock.test.ts`). Что заперто и чего не запирали соседние тесты:
 *
 * п.2 (регрессия прода, флаг off):
 *   - `KidsLayerSheet`: без флага ровно две строки («Общая лента» / SWAP Kids), три — только
 *     под `SHOP_FEED`;
 *   - `UnseenBadge`: без флага всегда null;
 *   - `api/favorites`: без флага `/favorites/all` не дёргается вовсе — экран получает прежний
 *     `GET /favorites` (экран 17 построен по QA-4, и «товаров нет в коде избранного» больше не
 *     инвариант; инвариант — «без флага нет запроса и нет товаров»);
 *   - `FavoritesScreenClassic`: прежняя раскладка товаров не знает вообще;
 *   - `FavoritesTray`: ярлык «Shop» без флага — прежний `Text`, вход гасит счётчик;
 *   - `FavoriteFeedCard`: без флага виньетка, тема `BAND.dark`;
 *   - `TabNavigatorFloating`: бейдж только компонентом, который сам гасится без флага.
 *
 * п.7 (инварианты §0 в Shop):
 *   - свайп вправо в Shop без корешка и без баллов: дека и карточка не знают про claim-prompt,
 *     заявки, холды, `price_points`, шторки;
 *   - «В магазин» одним тапом: `productOut` → `Linking.openURL`, без шторки;
 *   - только финальная цена: ни `old_price`, ни зачёркивания ни в одном новом файле Shop;
 *   - зелёный только у «Отдать»: `Button` в пустых состояниях без `variant`, никакого
 *     `color.give*` в файлах Shop;
 *   - `user_id` не участвует в уходе к магазину.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { SHOP_FEED } from '../../../lib/shopFeed';

const SRC = join(__dirname, '..', '..', '..');
const read = (rel: string): string => {
  const text = readFileSync(join(SRC, rel), 'utf8');
  expect(text.length).toBeGreaterThan(0);
  return text;
};
/** Код без комментариев: запреты §0 — на строки для человека, не на пояснения. */
const stripComments = (src: string): string =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
    .replace(/\s\/\/[^\n]*$/gm, '');

describe('флаг', () => {
  it('SHOP_FEED поднят (выкат 28.09)', () => {
    // Дев-переключатель `EXPO_PUBLIC_SHOP_FEED` в jest не поднят (файл `.env` сюда не читается),
    // поэтому здесь видно именно релизное значение — то, что уедет по OTA. Замки ниже — по
    // исходнику: ветки «без флага» обязаны остаться на месте, откат — это снова `false`.
    expect(SHOP_FEED).toBe(true);
  });
});

describe('п.2: без флага UI как сегодня', () => {
  it('KidsLayerSheet: две строки в ветке без флага, три — только под SHOP_FEED', () => {
    const src = read('components/feed/KidsLayerSheet.tsx');
    // Ветку выбирает проп `shopFeed` (REL: живой Shop), по умолчанию — сам флаг.
    expect(src).toMatch(/\{ position, onPick, shopFeed = SHOP_FEED \}/);
    const at = src.indexOf('{shopFeed ? (');
    expect(at).toBeGreaterThan(0);
    const elseAt = src.indexOf(') : (', at);
    expect(elseAt).toBeGreaterThan(at);
    const endAt = src.indexOf('</>', elseAt);
    expect(endAt).toBeGreaterThan(elseAt);
    const flagOn = src.slice(at, elseAt);
    const flagOff = src.slice(elseAt, endAt);
    // Ветка с флагом строит строки из LAYER_SHEET_ORDER (три позиции), без флага — две руками.
    expect(flagOn).toMatch(/LAYER_SHEET_ORDER\.map\(/);
    expect(flagOff.match(/<Row\b/g)).toHaveLength(2);
    expect(flagOff).toMatch(/caption="Вещи для себя"/);
    expect(flagOff).toMatch(/caption="Детские вещи"/);
    expect(flagOff).toMatch(/onPress=\{\(\) => pick\('free'\)\}/);
    expect(flagOff).toMatch(/onPress=\{\(\) => pick\('kids'\)\}/);
    expect(flagOff).toMatch(/<KidsWordmark size=\{19\} \/>/);
    expect(flagOff).not.toMatch(/LayerWordmark|'main'/);
  });

  it('UnseenBadge: без флага null, независимо от счётчика', () => {
    const src = read('components/shop/UnseenBadge.tsx');
    expect(src).toMatch(/const label = SHOP_FEED \? unseenBadgeLabel\(count\) : null;/);
    expect(src).toMatch(/if \(label == null\) return null;/);
  });

  it('оба навигатора вешают бейдж только компонентом (нет своих условий на счётчик)', () => {
    for (const rel of ['navigation/TabNavigatorClassic.tsx', 'navigation/TabNavigatorFloating.tsx']) {
      const src = read(rel);
      expect(src).toMatch(/<UnseenBadge \/>/);
      expect(src).not.toMatch(/unseenCount|unseenBadgeLabel/);
    }
  });

  // Экран 17 построен (дефект QA-4), поэтому прежний замок «в избранном нет ни слова о товарах»
  // больше не выражает инвариант: `FavoritesTray` ОБЯЗАН читать `/favorites/all` под флагом.
  // Инвариант сместился в один слой ниже — в `api/favorites`: без флага новая ручка не
  // дёргается вовсе, экран получает прежний `GET /favorites` и список из одних вещей.
  it('без флага товары не грузятся: /favorites/all за SHOP_FEED, сеть та же, что была', () => {
    const src = stripComments(read('api/favorites.ts'));
    expect(src).toMatch(/if \(!SHOP_FEED\) return getFavorites\(\)\.then\(itemEntries\);/);
    expect(src).toMatch(/api<unknown>\('\/favorites\/all'\)\.then\(parseFavoriteEntries\)/);
    // Порядок важен: ранний выход стоит ДО обращения к новой ручке.
    expect(src.indexOf('!SHOP_FEED')).toBeLessThan(src.indexOf("'/favorites/all'"));
    // Конверт старого ответа не выдумывает полей товара.
    const lib = stripComments(read('lib/favoriteEntries.ts'));
    expect(lib).toMatch(/kind: 'item' as const, saved_at: '', item, product: null/);
  });

  it('FavoritesScreenClassic: прежняя раскладка товаров не знает вовсе', () => {
    const src = read('screens/favorites/FavoritesScreenClassic.tsx');
    expect(src).not.toMatch(/from '\.\.\/\.\.\/api\/shop'/);
    expect(src).not.toMatch(/favorites\/all|FavoriteEntry|FavoriteProduct|kind === 'product'|ShopProduct/);
    expect(src).toMatch(/useShop\.getState\(\)\.markSeen\(\);/);
  });

  it('FavoritesTray: вход на вкладку гасит счётчик, ярлык слоя по флагу', () => {
    const tray = read('screens/favorites/FavoritesTray.tsx');
    expect(tray).toMatch(/useShop\.getState\(\)\.markSeen\(\);/);
    expect(tray).toMatch(/SHOP_FEED \? \(\s*<LayerWordmark position="main" size=\{LAYER_SIZE\.section\} \/>\s*\) : \(\s*<Text style=\{styles\.layerAcc\}>Shop<\/Text>\s*\)/);
  });

  it('FavoriteFeedCard: виньетка и BAND.dark всегда; стекла в избранном нет и с флагом (22.09)', () => {
    const src = read('components/favorites/FavoriteFeedCard.tsx');
    expect(src).toMatch(/const band = BAND\.dark;/);
    expect(src).toMatch(/<Image source=\{VIGNETTE\}/);
    expect(src).not.toMatch(/GlassBand|cardBand\(/);
    expect(src).toMatch(/contentPosition=\{cardPhotoPosition\(\)\}/);
  });

  it('SwipeCard: фото товара и второй экран — товар только по kind="product", вещь как раньше', () => {
    const src = read('components/feed/SwipeCard.tsx');
    expect(src).toMatch(/props\.kind === 'product' \? \{ kind: 'product', product: props\.product \} : \{ item: props\.item \}/);
    // Вещь (`cover`) по-прежнему кадрируется через `cardPhotoPosition()`; вписанный кадр товара
    // (макет 28.09) — по центру.
    expect(src).toMatch(/const basePosition = fit === 'contain' \? 'center' : cardPhotoPosition\(\);/);
    expect(src).toMatch(/contentPosition=\{photoPosition\}/);
  });

  it('App.tsx: оба мостика зовутся без условий, а выходят по флагу сами', () => {
    const app = readFileSync(join(SRC, '..', 'App.tsx'), 'utf8');
    expect(app).toMatch(/^installFeedPositionSync\(\);$/m);
    expect(app).toMatch(/^installOnboardingSync\(\);$/m);
    expect(read('store/feedModeSync.ts')).toMatch(/if \(!SHOP_FEED \|\| installed\) return;/);
    expect(read('store/onboardingSync.ts')).toMatch(/if \(!SHOP_FEED \|\| installed\) return;/);
  });
});

describe('п.7: инварианты §0 в Shop', () => {
  const SHOP_FILES = [
    'components/shop/ShopSwipeDeck.tsx',
    'components/shop/ShopSwipeCard.tsx',
    'components/shop/ShopGridCard.tsx',
    'components/shop/ShopEmptyState.tsx',
    'components/shop/ShopAxisEditor.tsx',
    'components/shop/ShopSearchField.tsx',
    'components/shop/ShopSearchPanel.tsx',
    'components/shop/RefineChips.tsx',
    'components/shop/ShopDividerCard.tsx',
    'components/shop/ShopSearchEnd.tsx',
    'components/shop/HintTooltip.tsx',
    'components/shop/UnseenBadge.tsx',
    'screens/shop/ShopFeedScreen.tsx',
    'screens/shop/ShopProductScreen.tsx',
    'screens/shop/ShopStoreScreen.tsx',
    'lib/shopScreen.ts',
    'lib/shopSearch.ts',
    'lib/shopCard.ts',
    'lib/shopApi.ts',
    'api/shop.ts',
    'types/shop.ts',
    'types/shopApi.ts',
  ];

  it('свайп вправо в Shop бесплатный и без корешка: дека/карточка/лента не знают про заявки и баллы', () => {
    for (const rel of ['components/shop/ShopSwipeDeck.tsx', 'components/shop/ShopSwipeCard.tsx', 'screens/shop/ShopFeedScreen.tsx']) {
      const code = stripComments(read(rel));
      expect(code).not.toMatch(/ClaimPrompt|claimPrompt|claimStub|ClaimStub|requestItem|\/request\b|usePoints|price_points|balance|HOLD|hold\(/);
    }
    // Дека и карточка вовсе без шторок; в ленте шторки только у переключателя лент и фильтров.
    for (const rel of ['components/shop/ShopSwipeDeck.tsx', 'components/shop/ShopSwipeCard.tsx']) {
      expect(stripComments(read(rel))).not.toMatch(/BottomSheet|ConfirmSheet/);
    }
    // Свайп вправо = favoriteProduct, влево = skipProduct; ничего третьего (ни шторки, ни навигации).
    const feed = stripComments(read('screens/shop/ShopFeedScreen.tsx'));
    const onSwipe = /const onSwipe = useCallback\(([\s\S]*?)\n  \);/.exec(feed)?.[1] ?? '';
    expect(onSwipe.length).toBeGreaterThan(0);
    // S-LOG: оба решения несут довесок сигналов (позиция, dwell, ε) и едут через очередь ретраев.
    expect(onSwipe).toMatch(/if \(dir === 'take'\) \{[\s\S]*?favoriteProduct\(product\.id, signals\)/);
    // M14: скип несёт и «под фильтром ли» — бэк берёт такой скип во вкус с половинным весом.
    expect(onSwipe).toMatch(/skipProduct\(product\.id, signals, underFilter\)/);
    expect(onSwipe).toMatch(/swipeQueue[\s\S]*?\.run\(`shop:\$\{product\.id\}`/);
    expect(onSwipe).not.toMatch(/present\(|open\(|navigate\(/);
  });

  it('«В магазин» одним тапом: productOut → Linking.openURL, без шторки, subid не из user_id', () => {
    const code = stripComments(read('screens/shop/ShopProductScreen.tsx'));
    // d1af84a (security M-2): между productOut и openURL появился гард на схему https?://,
    // сам инвариант (один тап, без шторки) не изменился.
    // 05.10: третьим аргументом уезжает метка «откуда открыт экран» для события ухода; это не
    // человек и не subid, инвариант ниже (никаких id человека в запросе) держится.
    expect(code).toMatch(
      /productOut\(product\.id, sku\?\.id \?\? null, entry\)\s*\.then\(\(\{ url \}\) => \{?/,
    );
    expect(code).toMatch(/Linking\.openURL\(url\)/);
    expect(code).toMatch(/\/\^https\?:\\\/\\\/\/i\.test\(url\)/);
    expect(code).not.toMatch(/BottomSheetModal|ConfirmSheet|Alert\.alert/);
    expect(code).not.toMatch(/user_id|userId|subid/);
    const api = stripComments(read('api/shop.ts'));
    expect(api).toMatch(
      /const body: \{ sku_id: number \| null; entry\?: ShopOutEntry; explore\?: boolean \} = \{\s*sku_id: skuId \?\? null,\s*\};/,
    );
    expect(api).toMatch(/if \(entry\) body\.entry = entry;/);
    // Волна 2: признак ε-показа — флаг выдачи, не человек (D-60).
    expect(api).toMatch(/if \(explore != null\) body\.explore = explore;/);
    expect(api).not.toMatch(/user_id|userId|subid/);
  });

  it.each(SHOP_FILES)('%s: только финальная цена, зачёркнутой цены нет', (rel) => {
    const code = stripComments(read(rel));
    expect(code).not.toMatch(/old_price|oldPrice|oldprice|strike/);
    // Единственное зачёркивание в Shop — ярлык распроданного РАЗМЕРА на экране товара
    // (`sizeTextOut`), не цена. Всё остальное зачёркивание — нарушение D-0.25.
    const strikes = code.match(/lineThrough|line-through/g) ?? [];
    if (rel === 'screens/shop/ShopProductScreen.tsx') {
      expect(strikes).toHaveLength(1);
      expect(code).toMatch(/sizeTextOut: \{ color: color\.muted, textDecorationLine: 'line-through' \}/);
      expect(code).not.toMatch(/price[^\n]*line-through|line-through[^\n]*price/i);
    } else {
      expect(strikes).toHaveLength(0);
    }
  });

  it.each(SHOP_FILES)('%s: зелёный только у «Отдать» — токенов give здесь нет', (rel) => {
    const code = stripComments(read(rel));
    expect(code).not.toMatch(/color\.give\b|color\.giveDeep|color\.giveTint|variant="give"/);
  });

  it('пустые состояния Shop: Button без варианта = primary = графит btnBg', () => {
    const empty = read('components/shop/ShopEmptyState.tsx');
    expect(empty).toMatch(/<Button label=\{cta\} onPress=\{onCta\} style=\{styles\.cta\} \/>/);
    const button = read('components/ui/Button.tsx');
    expect(button).toMatch(/variant = 'primary'/);
    expect(button).toMatch(/primary: \{ backgroundColor: color\.btnBg \}/);
  });

  it('смена ленты сбрасывает фильтры Shop (спек §2.3)', () => {
    const feed = read('screens/shop/ShopFeedScreen.tsx');
    expect(feed).toMatch(/const switchPosition = useCallback\([\s\S]*?setFilters\(SHOP_FILTERS_EMPTY\);[\s\S]*?setFeedPosition\(next\);/);
  });

  it('тексты §2.5 обязательные — на месте', () => {
    const copy = read('lib/shopScreen.ts');
    expect(copy).toContain("noFeedTitle: 'Магазины подключаются'");
    expect(copy).toContain("deckEndTitle: 'Ты пересмотрела всё'");
    expect(copy).toContain("storeConditions: 'Продавец и условия покупки на сайте магазина'");
    // «Try on» не переводим: в копии Shop нет «Примерить» как подписи бейджа.
    expect(copy).not.toMatch(/'Примерь'|'Примерить'/);
  });

  // QA-10: обязательная фраза стоит ВСЕГДА, `conditions_text` её не вытесняет, а обещания
  // доставки за магазин на экране больше нет.
  it('экран магазина: обязательная фраза безусловна, хардкода доставки нет', () => {
    const screen = stripComments(read('screens/shop/ShopStoreScreen.tsx'));
    expect(screen).toMatch(/<Text style=\{styles\.cond\}>\{SHOP_COPY\.storeConditions\}<\/Text>/);
    expect(screen).toMatch(/conditions \? <Text style=\{styles\.cond\}>\{conditions\}<\/Text> : null/);
    expect(screen).not.toMatch(/storeDelivery/);
    // По КОДУ без комментариев: в шапке `SHOP_COPY` снятая строка объяснена словами.
    expect(stripComments(read('lib/shopScreen.ts'))).not.toMatch(/storeDelivery|Доставка по России/);
  });
});
