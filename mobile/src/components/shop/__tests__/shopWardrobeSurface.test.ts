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
    expect([...PRODUCT.matchAll(/<Button\b/g)]).toHaveLength(1);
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

describe('плитка шкафа: один слой происхождения', () => {
  it('метку выбирает `originPill`, а не сравнение source_type в разметке', () => {
    expect(TILE).toMatch(/originPill\(item\)/);
    expect(TILE).not.toMatch(/source_type === 'FEED_ITEM'|source_type === 'SHOP_PRODUCT'/);
  });

  it('пилюля одна на оба происхождения: тот же угол, тот же стиль', () => {
    expect([...TILE.matchAll(/styles\.savedPill\b/g)].length).toBeGreaterThan(0);
    expect(TILE).toMatch(/<View style=\{styles\.savedPill\}[\s\S]{0,200}\{origin\.label\}/);
    expect(TILE).not.toMatch(/shopPill|styles\.shopBadge/);
  });

  it('состояние вещи по-прежнему перебивает происхождение', () => {
    expect(TILE).toMatch(/const origin = marker == null && item != null \? originPill\(item\) : null/);
  });

  it('метка озвучивается скринридеру: на слух товар иначе неотличим от своей вещи', () => {
    expect(TILE).toMatch(/\(marker \?\? origin\)\?\.label\.toLowerCase\(\)/);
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
    expect(SHEET).toMatch(/nav\.navigate\('ShopProduct', \{ id: productId \}\)/);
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
