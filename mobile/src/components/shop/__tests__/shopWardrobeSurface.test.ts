/**
 * D-0.47, разметка: что именно стоит на экране товара, на плитке шкафа и в шторке вещи.
 *
 * Тест читает ИСХОДНИК (приём `glassCard.test.ts` / `qaShopFeedOffSource.test.ts`): компонентного
 * рендера в этом jest нет, а решения по вёрстке здесь ровно те, которые ломаются молча — «В
 * гардероб» дорастает до второй залитой кнопки и начинает спорить с «В магазин», метка на карточке
 * превращается в бейджик со своим тоном, «Отдать даром» возвращается к вещи, которую отдать
 * нельзя. Каждое из трёх один раз уже было поводом отдельной правки в соседних фичах.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const SRC = join(__dirname, '..', '..', '..');
const read = (rel: string): string => readFileSync(join(SRC, rel), 'utf8');

/** Без комментариев: в них живут те же слова, и совпадение по ним ничего не доказывает. */
const stripComments = (s: string): string =>
  s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

const PRODUCT = stripComments(read('screens/shop/ShopProductScreen.tsx'));
const ROW = stripComments(read('components/shop/ShopWardrobeRow.tsx'));
const TILE = stripComments(read('components/wardrobe/WardrobeTile.tsx'));
const SHEET = stripComments(read('components/wardrobe/WardrobeItemSheet.tsx'));

describe('экран товара: «В магазин» остаётся главным призывом', () => {
  it('залитая кнопка на экране ровно одна, и это «В магазин» в доке', () => {
    const buttons = [...PRODUCT.matchAll(/<Button\b[\s\S]*?\/>/g)].map((m) => m[0]);
    expect(buttons.filter((b) => !b.includes('variant="ghost"'))).toHaveLength(1);
    // Контурная — только «У меня есть похожий» из образа (7в, 2.0): она не спорит с «В магазин».
    const ghosts = buttons.filter((b) => b.includes('variant="ghost"'));
    expect(ghosts.length).toBeLessThanOrEqual(1);
    ghosts.forEach((g) => expect(g).toContain('label="У меня есть похожий"'));
    expect(PRODUCT).toMatch(/<Button\s+label=\{toStoreLabel\(pick\?\.size_label\)\}/);
    expect(PRODUCT).toMatch(/style=\{styles\.cta\}/);
  });

  it('«В гардероб» — утопленная строка, а не кнопка и не второй док', () => {
    expect(PRODUCT).toMatch(/<ShopWardrobeRow[\s\S]{0,400}onPress=\{toggleWardrobe\}/);
    expect(ROW).toMatch(/backgroundColor: color\.surfaceSunk/);
    // Ни заливки действия (графит кнопки / зелёный «отдаю»), ни шеврона: строка ничего не
    // открывает, а шеврон обещает переход.
    expect(ROW).not.toMatch(/color\.btnBg|color\.give\b|chevron-forward/);
  });

  it('строка стоит в группе действий над товаром, до справочной части', () => {
    const order = ['SHOP_COPY.sizesOnSite', '<ShopWardrobeRow', "nav.navigate('ShopStore'"];
    let at = -1;
    for (const anchor of order) {
      const next = PRODUCT.indexOf(anchor);
      expect(next).toBeGreaterThan(at);
      at = next;
    }
  });

  it('сердце в шапке на месте, экран его не потерял', () => {
    expect(PRODUCT).toMatch(/onPress=\{toggleSaved\}/);
    expect(PRODUCT).toMatch(/name=\{saved \? 'heart' : 'heart-outline'\}/);
  });

  it('состояния строки считает один предикат, а не тернарники разметки', () => {
    expect(PRODUCT).toMatch(/state=\{shopWardrobeRowState\(\{/);
    expect(PRODUCT).toMatch(/enabled: WARDROBE_ENABLED/);
    expect(PRODUCT).toMatch(/busy: wardrobeBusy/);
  });

  it('хаптика по грамматике проекта: добавили — commit, убрали — oops', () => {
    expect(PRODUCT).toMatch(/if \(next\) haptics\.commit\(\);\s*else haptics\.oops\(\);/);
    // `moment` зарезервирован за двумя социальными пиками — здесь его быть не может.
    expect(PRODUCT).not.toMatch(/haptics\.moment/);
  });

  it('отказ уходит в тост и откатывает состояние', () => {
    expect(PRODUCT).toMatch(/setInWardrobe\(!next\)/);
    expect(PRODUCT).toMatch(/shopWardrobeAddError\(err\)/);
  });
});

describe('плитка шкафа: слоёв поверх кадра нет', () => {
  it('пилюли происхождения сняты — откуда вещь, видно в её шторке (владелец 23.09)', () => {
    expect(TILE).not.toMatch(/originPill|savedPill/);
    expect(TILE).not.toMatch(/Из магазина|Избранное/);
    // И не вернулись обходом — сравнением source_type прямо в разметке.
    expect(TILE).not.toMatch(/source_type === 'FEED_ITEM'|source_type === 'SHOP_PRODUCT'/);
  });

  it('недоступность — гашеный кадр, а не плашка поверх него', () => {
    expect(TILE).toMatch(/const wash = unavailable \? DIM_UNAVAILABLE : 1/);
    expect(TILE).not.toMatch(/goneBand|goneText|rotate: '-16deg'/);
  });

  it('состояние озвучивается скринридеру: затемнение на слух не читается', () => {
    expect(TILE).toMatch(/marker\?\.label\.toLowerCase\(\)/);
  });
});

describe('шторка вещи: у товара магазина нет «Отдать даром»', () => {
  it('ветки выбирает `wardrobeGiveMode`, товар идёт первым', () => {
    expect(SHEET).toMatch(/const giveMode = item != null \? wardrobeGiveMode\(item\) : 'give'/);
    const shopAt = SHEET.indexOf("giveMode === 'shop'");
    const giveAt = SHEET.indexOf('onPress={onGive}');
    expect(shopAt).toBeGreaterThan(-1);
    expect(giveAt).toBeGreaterThan(shopAt);
  });

  it('ссылка ведёт на НАШ экран товара: пометка рекламы и erid живут там', () => {
    expect(SHEET).toMatch(
      /nav\.navigate\('ShopProduct', \{ id: productId, from: 'wardrobe', source: 'wardrobe' \}\)/,
    );
    // Партнёрскую ссылку выдаёт только `POST /shop/…/out`, и открывать браузер отсюда нельзя.
    expect(SHEET).not.toMatch(/Linking\.openURL|productOut/);
  });

  it('вести некуда — ссылки нет: выключенный SHOP_FEED или распроданный товар', () => {
    expect(SHEET).toMatch(/SHOP_FEED && shopProduct != null && shopProduct\.available/);
    expect(SHEET).toMatch(/shopProduct != null && !shopProduct\.available/);
  });

  it('цена в строке — СЕГОДНЯШНЯЯ, из живой карточки товара', () => {
    expect(SHEET).toMatch(/shopProductLine\(shopProduct\)/);
    expect(SHEET).not.toMatch(/item\.price|saved_price/);
  });
});

const GRID = stripComments(read('components/shop/ShopGridCard.tsx'));
const FEED = stripComments(read('screens/shop/ShopFeedScreen.tsx'));
const STORE = stripComments(read('screens/shop/ShopStoreScreen.tsx'));
const TRAY = stripComments(read('screens/favorites/FavoritesTray.tsx'));

describe('сетка магазина: метка «уже в шкафу» та же, что в колоде (хвост D-0.47, 23.09)', () => {
  it('источник метки один — productFactChips, а не своё сравнение in_wardrobe', () => {
    expect(GRID).toMatch(/productFactChips\(product\)/);
    expect(GRID).not.toMatch(/product\.in_wardrobe/);
  });

  it('метка живёт в строке цены: мета двухстрочная, как у FeedCard, и без слоя поверх кадра', () => {
    expect([...GRID.matchAll(/numberOfLines=\{1\}/g)]).toHaveLength(2);
    expect(GRID).not.toMatch(/position: 'absolute'/);
    // Скринридеру метка читается вместе с названием и ценой, а не теряется в вложенном Text.
    expect(GRID).toMatch(/accessibilityLabel=\{\[product\.title, formatRub\(product\.price\), \.\.\.facts\]/);
  });
});

describe('«В гардероб» знает, откуда открыт экран товара (`entry`)', () => {
  it('каждый вход на экран товара подписывает себя параметром `from`', () => {
    expect(FEED).toMatch(/navigate\('ShopProduct', \{ id: product\.id, from: 'feed', source \}\)/);
    expect(STORE).toMatch(
      /navigate\('ShopProduct', \{ id: product\.id, from: 'store', source: 'store' \}\)/,
    );
    expect(TRAY).toMatch(
      /navigate\('ShopProduct', \{\s*id: product\.id,\s*saved: true,\s*from: 'favorites',/,
    );
  });

  it('экран передаёт `entry` в ручку добавления и только в неё', () => {
    expect(PRODUCT).toMatch(/addProductToWardrobe\(productId, entry\)/);
    expect(PRODUCT).toMatch(/removeProductFromWardrobe\(productId\)/);
  });
});
