/**
 * Примерка товара из ленты Shop (05.10). Замки по исходнику, как у соседних тестов Shop: jest
 * компонентов не рендерит, а сломаться здесь может именно связка.
 *
 * Что случилось до правки: пилюлю «Try on» рисовал общий `CardChrome` на каждой карточке Shop, а
 * зоны тапа у колоды Shop не было, и тап по пилюле листал фото (владелец 05.10). Запираем обе
 * половины: пилюля появляется только по флагу сервера, и там, где она есть, тап её ловит.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { tryOnHitWidth } from '../../../lib/narrowLayout';

const SRC = join(__dirname, '..', '..', '..');
const read = (p: string) => readFileSync(join(SRC, p), 'utf8');

const DECK = read('components/shop/ShopSwipeDeck.tsx');
const FEED_DECK = read('components/feed/SwipeDeck.tsx');
const SCREEN = read('screens/shop/ShopFeedScreen.tsx');
const SHEET = read('components/feed/TryOnSheet.tsx');
const API = read('api/tryon.ts');
const CHROME = read('components/feed/CardChrome.tsx');

describe('колода Shop: тап по пилюле «Try on»', () => {
  it('зона живёт только у карточек с флагом сервера, по которому нарисована пилюля', () => {
    expect(DECK).toMatch(/const canTryOn = !!onTryOn && product\.tryon_available;/);
    expect(CHROME).toMatch(/hasTryOn: product\.tryon_available,/);
  });

  it('зона проверяется раньше магазина, инфо-полосы и листания фото', () => {
    const tap = DECK.slice(DECK.indexOf('const tap = Gesture.Tap()'));
    const tryOn = tap.indexOf('runOnJS(openTryOn)');
    expect(tryOn).toBeGreaterThan(-1);
    expect(tryOn).toBeLessThan(tap.indexOf('runOnJS(openStore)'));
    expect(tryOn).toBeLessThan(tap.indexOf('runOnJS(open)()'));
    expect(tryOn).toBeLessThan(tap.indexOf('runOnJS(stepPhoto)'));
    expect(tap).toMatch(/canTryOn && e\.y < TRYON_HIT_H && e\.x > cardW\.value - tryOnHitW/);
  });

  it('геометрия зоны та же, что у колоды Даром: пилюля общая и стоит там же', () => {
    const height = (src: string) => /const TRYON_HIT_H = (\d+);/.exec(src)?.[1];
    expect(height(DECK)).toBeDefined();
    expect(height(DECK)).toBe(height(FEED_DECK));
    expect(DECK).toMatch(/tryOnHitWidth\(width - DECK_PAD_H \* 2\)/);
    // Зона не шире половины карточки: левая половина остаётся листанию назад.
    expect(tryOnHitWidth(366)).toBeLessThanOrEqual(183);
  });

  it('скринридеру примерка доступна действием, как в колоде Даром', () => {
    expect(DECK).toMatch(/\.\.\.\(canTryOn \? \[\{ name: 'tryon', label: 'Примерить' \}\] : \[\]\)/);
    expect(DECK).toMatch(/case 'tryon':\s*openTryOn\(\);/);
  });
});

describe('экран ленты Shop: шторка примерки', () => {
  it('шторка смонтирована, а тап открывает её для товара', () => {
    expect(SCREEN).toMatch(/<TryOnSheet ref=\{tryOnRef\} onVisibleChange=\{setTryOnUp\} \/>/);
    expect(SCREEN).toMatch(/tryOnRef\.current\?\.openProduct\(product\)/);
    expect(SCREEN).toMatch(/onTryOn=\{onTryOn\}/);
  });

  it('пока шторка открыта, часы внимания карточки стоят', () => {
    expect(SCREEN).toMatch(/const paused = [^;]*\|\| tryOnUp;/);
  });
});

describe('шторка примерки: вещь и товар', () => {
  it('товар уходит на сервер своим полем, вещь прежним', () => {
    expect(SHEET).toMatch(
      /subject\.kind === 'product'\s*\? await runProductTryOn\(subject\.id, body\)\s*: await runTryOn\(subject\.id, body\)/,
    );
    const product = API.slice(API.indexOf('export function runProductTryOn'));
    expect(product.slice(0, product.indexOf('\n}\n'))).toMatch(/form\.append\('product_id'/);
    expect(product.slice(0, product.indexOf('\n}\n'))).not.toMatch(/'item_id'/);
  });

  it('кэш результата и ключи картинок не путают вещь и товар с одинаковым id', () => {
    expect(SHEET).toMatch(/key: `item-\$\{item\.id\}`/);
    expect(SHEET).toMatch(/key: `product-\$\{product\.id\}`/);
    expect(SHEET).toMatch(/lastTryOns\.get\(next\.key\)/);
    expect(SHEET).toMatch(/lastTryOns\.set\(subject\.key,/);
    expect(SHEET).not.toMatch(/lastTryOns\.(get|set)\([a-z]+\.id\b/);
  });

  it('у результата товара есть оговорка, что это не фото; у вещи Даром её нет', () => {
    expect(SHEET).toMatch(
      /subject\.kind === 'product' && showingResult \? \(\s*<Text style=\{styles\.note\}>\s*Изображение создано автоматически\. Посадка и цвет могут отличаться\./,
    );
  });

  it('«В магазин» под результатом товара есть только вместе с пометкой рекламы', () => {
    // Legal 05.10: уход в магазин из шторки это реклама, без юрлица и erid кнопки быть не может.
    // Строка приезжает с экрана товара; не приехала, значит кнопки нет.
    expect(SHEET).toMatch(
      /const storeCta = subject\?\.kind === 'product' && showingResult && adLine != null;/,
    );
    expect(SHEET).toMatch(/setAdLine\(adMarkLine\(detail\)\)/);
    const block = SHEET.slice(SHEET.indexOf('{storeCta ? ('));
    const cta = block.slice(0, block.indexOf(') : null}'));
    expect(cta).toMatch(/label=\{SHOP_COPY\.toStore\}/);
    expect(cta).toMatch(/<Text style=\{styles\.ad\}[^>]*>\s*\{adLine\}\s*<\/Text>/);
  });

  it('уход тот же, что с экрана товара: ссылка с сервера, только http(s), внешний браузер', () => {
    const out = SHEET.slice(SHEET.indexOf('const goOut = useCallback'));
    const body = out.slice(0, out.indexOf('}, [subject, outBusy, onStoreOut]);'));
    // Метка `tryon`: уход из шторки отличим в событии от ухода с экрана товара.
    expect(body).toMatch(/productOut\(id, null, 'tryon'\)/);
    expect(read('screens/shop/ShopProductScreen.tsx')).toMatch(
      /productOut\(product\.id, sku\?\.id \?\? null, entry\)/,
    );
    expect(body).toMatch(/if \(!\/\^https\?:\\\/\\\/\/i\.test\(url\)\) throw new Error\('bad_scheme'\);/);
    expect(body).toMatch(/return Linking\.openURL\(url\);/);
    // Товар остаётся в сохранённых, как после ухода с экрана товара.
    expect(body).toMatch(/favoriteProduct\(id\)/);
    // Человека в запросе ухода нет: его добавляет сервер по токену, как везде (D-60).
    expect(body).not.toMatch(/user_?[iI]d/);
  });

  it('залитая кнопка в шторке одна, цены и названия магазина рядом с результатом нет', () => {
    expect(SHEET).toMatch(/variant=\{storeCta \? 'ghost' : 'primary'\}/);
    expect(SHEET).not.toMatch(/formatRub|store\.name|\.price\b/);
  });
});

describe('экран товара: вход в примерку', () => {
  const PRODUCT = read('screens/shop/ShopProductScreen.tsx');
  const ROW = read('components/shop/ShopTryOnRow.tsx');

  it('строка «Примерить на себе» стоит по тому же флагу сервера, что пилюля в ленте', () => {
    expect(PRODUCT).toMatch(
      /\{product\.tryon_available \? <ShopTryOnRow onPress=\{openTryOn\} \/> : null\}/,
    );
    expect(PRODUCT).toMatch(/tryOnRef\.current\?\.openProduct\(product\)/);
    expect(ROW).toMatch(/SHOP_COPY\.tryOnTitle/);
  });

  it('шторка смонтирована, а уход из неё зажигает сердце на экране', () => {
    expect(PRODUCT).toMatch(/<TryOnSheet ref=\{tryOnRef\} onStoreOut=\{onTryOnStoreOut\} \/>/);
    expect(PRODUCT).toMatch(/const onTryOnStoreOut = useCallback\(\(\) => setSaved\(true\), \[\]\);/);
  });

  it('строка не вторая залитая кнопка: материал соседних строк, без шеврона', () => {
    expect(ROW).toMatch(/backgroundColor: color\.surfaceSunk/);
    expect(ROW).not.toMatch(/chevron-forward|<Button/);
  });
});
