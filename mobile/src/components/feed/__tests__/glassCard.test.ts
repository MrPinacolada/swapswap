/**
 * Карточка-стекло, одна на три ленты (D-0.20, спек 08-ui-final §2.2, обход §7 кадры 22–24).
 *
 * Этот jest компонентов не рендерит (jest.config.js — не jest-expo), поэтому замки по ИСХОДНИКУ:
 * тот же приём, что в `swipeCard.test.ts`. Что заперто:
 *
 *   1. БЕЗ ФЛАГА НИ ПИКСЕЛЯ: `CardChrome` по-прежнему тянет `card-vignette.png` и ставит его в
 *      ветке «не стекло»; `GlassBand` живёт только в ветке `cardBand() === 'glass'`; кроп фото
 *      идёт через `cardPhotoPosition()` (без флага `undefined`). Сам флаг в репозитории выключен.
 *   2. ПОЛОСА — ОДНО `expo-image`: без `expo-blur`, blur-вью и `backdrop`, `pointerEvents="none"`,
 *      `memo`, ключ ресайкла; в режиме заливки — альфа-маска, покрашенная `tintColor`.
 *   3. ГРАММАТИКИ: пилюля цены графитом (`color.btnBg`) на тех же метриках, что баллы; чип
 *      магазина — та же белая пилюля с квадратным логотипом; чип размеров ужимается в одну строку;
 *      чёрточки — по числу кадров товара.
 *   4. ТОВАР В КАРТОЧКЕ: `kind="product"` в `SwipeCard`/`CardChrome`; второй экран только у вещи;
 *      полароид товара не знает.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { cardBand, cardPhotoFit, cardPhotoPosition } from '../../../lib/glassBand';
import { SHOP_FEED } from '../../../lib/shopFeed';

const read = (name: string): string => {
  const text = readFileSync(join(__dirname, '..', name), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const CHROME = read('CardChrome.tsx');
const CARD = read('SwipeCard.tsx');
const BAND = read('GlassBand.tsx');
const TYPES = readFileSync(join(__dirname, '..', '..', '..', 'types', 'shop.ts'), 'utf8');

/** Ветка тернарника `cond ? (A) : (B)` из исходника: [A, B]. */
const branches = (src: string, cond: string): [string, string] => {
  const at = src.indexOf(cond);
  expect(at).toBeGreaterThan(0); // мета-замок: пустой разбор прошёл бы toMatch молча
  const rest = src.slice(at + cond.length);
  const elseAt = rest.indexOf('\n      ) : (\n');
  expect(elseAt).toBeGreaterThan(0);
  const tail = rest.slice(elseAt);
  const endAt = tail.indexOf('\n      )}\n');
  expect(endAt).toBeGreaterThan(0);
  return [rest.slice(0, elseAt), tail.slice(0, endAt)];
};

describe('без флага карточка не меняется ни на пиксель', () => {
  it('флаг поднят 28.09: карточка — стекло, фото сверху; без флага — виньетка, центр', () => {
    expect(SHOP_FEED).toBe(true);
    expect(cardBand()).toBe('glass');
    expect(cardPhotoPosition()).toBe('top');
    expect(cardBand(false)).toBe('vignette');
    expect(cardPhotoPosition(false)).toBeUndefined();
  });

  it('CardChrome по-прежнему импортирует виньетку и ставит её в ветке «не стекло»', () => {
    expect(CHROME).toMatch(/const VIGNETTE = require\('\.\.\/\.\.\/assets\/card-vignette\.png'\) as number;/);
    expect(CHROME).toMatch(/const VIGNETTE_H = 290;/);
    const [glass, vignette] = branches(CHROME, "{cardBand() === 'glass' ? (");
    expect(glass).toMatch(/<GlassBand\b/);
    expect(glass).not.toMatch(/VIGNETTE/);
    expect(vignette).toMatch(/<Image source=\{VIGNETTE\} style=\{styles\.vignette\} resizeMode="stretch"/);
    expect(vignette).not.toMatch(/GlassBand/);
    // `GlassBand` в разметке ровно один раз — только в ветке стекла.
    expect(CHROME.match(/<GlassBand\b/g)).toHaveLength(1);
  });

  it('кроп фото — через cardPhotoPosition(): без флага центр, как сегодня', () => {
    // Макет 28.09: вписанный целиком кадр товара стоит по центру, остальные — через
    // `cardPhotoPosition()`, как раньше.
    expect(CARD).toMatch(/const basePosition = fit === 'contain' \? 'center' : cardPhotoPosition\(\);/);
    // После ресайза карточки — равнозначный `{ top: 0 }` вместо 'top' (маска expo-image, D-172 п.6);
    // без флага позиция `undefined`, и подмена не срабатывает.
    expect(CARD).toMatch(/basePosition === 'top' && resizeEpoch % 2 === 1 \? TOP_POSITION_ALIAS : basePosition/);
    expect(CARD).toMatch(/contentPosition=\{photoPosition\}/);
    expect(CARD).not.toMatch(/contentPosition="top"/);
  });

  it('тема полосы одна и та же всегда — BAND.dark, и с флагом, и без (владелец 21.09)', () => {
    expect(CHROME).toMatch(/const band = BAND\.dark;/);
    expect(CHROME).toMatch(/const pill = BAND\.dark;/);
    expect(CHROME).not.toMatch(/glassPlan|bandThemeFor/);
  });
});

describe('GlassBand: только expo-image, без blur-вью', () => {
  it('никакого expo-blur, BlurView и backdrop: на Android они не блюрят вовсе', () => {
    // Запрет остаётся на ЖИВОЙ блюр экрана: `expo-blur` по своему README «only supports iOS»,
    // на Android рисует полупрозрачную плашку (то есть ту самую тёмную виньетку), а настоящий
    // блюр там включается экспериментальным `dimezisBlurView`, который перерисовывает и
    // размывает всё под собой КАЖДЫЙ кадр — в колоде под пальцем это худший случай.
    // `blurRadius` у `expo-image` из запрета выведен (владелец 21.09): это фильтр картинки в
    // пайплайне, считается один раз при декоде и кэшируется, и работает на обеих платформах.
    for (const src of [BAND, CHROME, CARD]) {
      expect(src).not.toMatch(/from 'expo-blur'|require\('expo-blur'\)|<BlurView|nativeBlur\(|backdropFilter/);
    }
    expect(CHROME).not.toMatch(/blurRadius/);
    expect(CARD).not.toMatch(/blurRadius/);
    // Клиентский блюр живёт ровно в одном месте — в полосе, и ровно с авторским радиусом.
    expect(BAND).toMatch(/blurRadius=\{GLASS_BLUR_PT\}/);
  });

  it('полоса — expo-image, презентационная, с ключом ресайкла', () => {
    expect(BAND).toMatch(/import \{ Image \} from 'expo-image';/);
    expect(BAND).toMatch(/export const GlassBand = memo\(function GlassBand\(/);
    expect(BAND).toMatch(/pointerEvents="none"/);
    expect(BAND).not.toMatch(/<Pressable|onPress=|Gesture/);
    expect(BAND).toMatch(/recyclingKey=\{`\$\{recyclingKey\}-band`\}/);
    expect(BAND).toMatch(/recyclingKey=\{`\$\{recyclingKey\}-wash`\}/);
    // Клиентский блюр — единственный ключ С НОМЕРОМ КАДРА (владелец 23.09): блюр это
    // преобразование картинки, и в переиспользованной вьюхе оно не применялось заново — на
    // втором кадре карточки под текстом стояла РЕЗКАЯ копия фото.
    expect(BAND).toMatch(/recyclingKey=\{`\$\{recyclingKey\}-blur-\$\{blurCacheKey\(blurred\.url\)\}`\}/);
    expect(BAND).toMatch(/recyclingKey=\{`\$\{recyclingKey\}-scrim`\}/);
    // Три взаимоисключающие ветки: серверная полоса / клиентский блюр со скримом / заливка.
    expect(BAND).toMatch(/\{geometry && bandUrl \? \(/);
    expect(BAND).toMatch(/\) : blurred \? \(/);
    expect(BAND.match(/<Image\b/g)).toHaveLength(4);
  });

  it('серверная полоса выровнена с фото (геометрия из lib), не растянута на 144', () => {
    expect(BAND).toMatch(/glassBandGeometry\(card, picture\)/);
    expect(BAND).toMatch(/left: geometry\.left,\s*bottom: 0,\s*width: geometry\.width,\s*height: geometry\.height,/);
    expect(BAND).toMatch(/contentFit="fill"/);
    // Не скачалась — заливка, а не голое фото под текстом.
    expect(BAND).toMatch(/onError=\{\(\) => setFailedUrl\(bandUrl\)\}/);
  });

  it('заливка — альфа-маска кромки, покрашенная tintColor в цвет низа фото', () => {
    expect(BAND).toMatch(/const EDGE = require\('\.\.\/\.\.\/assets\/glass-edge\.png'\) as number;/);
    expect(BAND).toMatch(/source=\{EDGE\}/);
    expect(BAND).toMatch(/tintColor=\{wash\.color\}/);
    expect(BAND).toMatch(/const wash = useMemo\(\(\) => glassWash\(blurhash\), \[blurhash\]\);/);
    // Плотность идёт от кадра: по хэшу 92 %, без хэша плато виньетки (избранное до blurhash'ей).
    expect(BAND).toMatch(/opacity: wash\.opacity/);
    expect(BAND).toMatch(/width: '100%'/);
  });

  it('во время драга не перерисовывается: стейт только замер карточки и провал загрузки', () => {
    expect(BAND.match(/useState/g)).toHaveLength(3); // импорт + два стейта
    expect(BAND).not.toMatch(/useEffect|useAnimatedStyle|useSharedValue/);
    // Повторный замер той же величины не меняет ссылку — лишнего рендера нет.
    expect(BAND).toMatch(/prev && prev\.width === width && prev\.height === h \? prev :/);
  });
});

describe('грамматики товара против вещи (обход §7, кадр 24)', () => {
  it('пилюля: цена графитом на метриках пилюли баллов, баллы по-прежнему розой', () => {
    // Цена — всегда капитель (цифры и ₽), перенос полей 0,5 вместо 1 у смешанного текста
    // (владелец 22.09: «текст в чипах не в середине» — цифры сидели на 1,1 pt выше).
    expect(CHROME).toMatch(/pricePill: \{ backgroundColor: color\.btnBg, paddingTop: 6\.5, paddingBottom: 7\.5 \}/);
    expect(CHROME).toMatch(/style=\{\[styles\.pointsPill, subject\.pill\.kind === 'price' && styles\.pricePill\]\}/);
    expect(CHROME).toMatch(/backgroundColor: color\.primaryDeep/);
    expect(CHROME).toMatch(/pill: \{ kind: 'price', label: priceLabel\(product\) \}/);
    expect(CHROME).toMatch(/pill: \{ kind: 'points', label: pointsLabel\(item\.price_points\) \}/);
    // Только финальная цена (D-0.25): зачёркнутой в карточке нет.
    expect(CHROME).not.toMatch(/old_price|line-through|lineThrough/);
  });

  it('магазин у товара — строка бренда над названием, без логотипа и без чипа (D-0.45, амендмент 2)', () => {
    // Владелец 22.09 после прогона impeccable: как у Lamoda — бренд строкой 12/600 над
    // названием; вордмарки сетей 6:1–9:1 не садятся ни в чип, ни сами по себе. Ни `logo_url`,
    // ни знака, ни `StoreChip` на карточке больше нет.
    expect(CHROME).toMatch(/\{subject\.store \? \(\s*<View\s*style=\{styles\.brandRow\}/);
    expect(CHROME).toMatch(/style=\{\[styles\.brand, band\.brand\]\}/);
    expect(CHROME).toMatch(/\{subject\.store\.name\}/);
    expect(CHROME).toMatch(/brandRow: \{ alignSelf: 'flex-start', maxWidth: '70%' \}/);
    expect(CHROME).toMatch(/brand: \{\s*fontSize: 12,\s*lineHeight: 15,\s*fontFamily: font\.semibold,\s*letterSpacing: 0\.36,/);
    expect(CHROME).toMatch(/brandDark: \{\s*color: 'rgba\(255,255,255,0\.82\)',\s*textShadowColor: 'rgba\(0,0,0,0\.45\)'/);
    // Бренд и название — одна группа (с 28.09 и один блок стекла): зазор между ними 3.
    expect(CHROME).toMatch(/subject\.store != null && styles\.titleWrapWithBrand/);
    expect(CHROME).toMatch(/titleWrapWithBrand: \{ gap: 3 \}/);
    expect(CHROME).not.toMatch(/StoreChip|StoreLogo|storeChipStyle|storeMarkSize|logo_url|STORE_CHIP_LOGO/);
    // Хозяйки у товара нет, магазина у вещи нет.
    expect(CHROME).toMatch(/owner: null,\s*store: product\.store,/);
    expect(CHROME).toMatch(/store: null,/);
  });

  it('чип хозяйки: круг 28 во всю высоту пилюли, в левый край (владелец 22.09)', () => {
    // «Чтобы круг читался как продолжение чипа, а не как элемент внутри него»: раньше 20 с
    // полем 4 — два скругления разной кривизны рядом.
    expect(CHROME).toMatch(/export const OWNER_CHIP_AVATAR = 28;/);
    const chip = /ownerChip: \{[\s\S]*?\n {2}\},/.exec(CHROME);
    expect(chip).not.toBeNull();
    expect(chip?.[0]).toMatch(/height: CHIP_H,/);
    expect(chip?.[0]).toMatch(/paddingRight: 12,/);
    expect(chip?.[0]).not.toMatch(/paddingLeft|paddingVertical/);
    expect(CHROME).toMatch(/const CHIP_H = 28;/);
  });

  it('чипов у товара нет, кроме метки «уже в гардеробе» (владелец 22.09, D-0.47)', () => {
    // Размеры смотрят на экране товара: у магазинов обычно вся линейка, чип только занимал место.
    expect(CHROME).not.toMatch(/sizesChipLabel|subject\.sizes|sizesChip|sizes_in_stock/);
    // Изъянов у товара не бывает вовсе; в слоте фактов — только `productFactChips`, и он пуст у
    // товара, которого нет в шкафу (заперто в `lib/__tests__/shopWardrobe.test.ts`).
    expect(CHROME).toMatch(
      /store: product\.store,[\s\S]{0,700}facts: productFactChips\(product\),\s*defects: \[\],/,
    );
    expect(CHROME).toMatch(/\{subject\.owner \|\| facts\.length > 0 \? \(/);
  });

  it('чёрточки — по числу кадров товара; у вещи как раньше', () => {
    expect(CHROME).toMatch(/props\.kind === 'product' \? productPhotoCount\(props\.product\) : props\.item\.photos\.length/);
    expect(CHROME).toMatch(/<PhotoDashes count=\{count\} index=\{idx\} tone=\{FIXED_TONE\} \/>/);
  });

  it('изъянов у товара нет; Try on у вещи по группе, у товара по флагу сервера', () => {
    // 05.10: у товара пилюлю решает `tryon_available` (сервер знает, есть ли годный кадр), а не
    // группа: пилюля по группе висела на всех карточках Shop и не делала ничего.
    expect(CHROME).toMatch(/defects: \[\],[\s\S]{0,260}hasTryOn: product\.tryon_available,/);
    expect(CHROME).not.toMatch(/canTryOnGroup\(product\./);
    expect(CHROME).toMatch(/hasTryOn: canTryOnGroup\(item\.group_key\),/);
  });
});

describe('товар в SwipeCard', () => {
  it('союз пропсов: вещь без kind, товар с kind="product"', () => {
    expect(CHROME).toMatch(/\| \{ kind\?: 'item'; item: FeedItem; product\?: undefined \}/);
    expect(CHROME).toMatch(/\| \{ kind: 'product'; product: ShopProductCard; item\?: undefined \}/);
    expect(CARD).toMatch(/type Props = CardSubjectProps & \{/);
    expect(CARD).toMatch(/<CardChrome\s+\{\.\.\.subject\}/);
  });

  it('кадры товара из pictures[] (адреса) и pictures_meta[] (blurhash), ключ ресайкла по товару без номера кадра', () => {
    expect(CARD).toMatch(/photos: productPhotoUris\(props\.product\)/);
    expect(CARD).toMatch(/blurhashes: productBlurhashes\(props\.product\)/);
    expect(CARD).toMatch(/variant: 'shop',/);
    expect(CARD).toMatch(/recyclingKey=\{photoRecyclingKey\(subjectId, subjectVariant\)\}/);
  });

  it('строка бренда меряется, как чип хозяйки: фрейм наружу через onStoreFrame, без Pressable', () => {
    expect(CARD).toMatch(/onStoreFrame\?: \(frame: Frame\) => void;/);
    expect(CARD).toMatch(/onStoreFrame=\{onStoreFrame\}/);
    expect(CHROME).toMatch(/onStoreFrame\?: \(frame: \{ x: number; y: number; w: number; h: number \}\) => void;/);
    // Строка 15 pt раздаётся до тап-таргета: 15 + 2×8 + слоп деки 2×9 = 49 ≥ 44.
    expect(CHROME).toMatch(/const BRAND_TAP_PAD = 8;/);
    // С 28.09 бренд внутри блока названия: к его y добавляются ряд и блок (info → ряд → блок).
    expect(CHROME).toMatch(/y: infoY\.current \+ row\.y \+ block\.y \+ b\.y - BRAND_TAP_PAD,\s*w: b\.w,\s*h: b\.h \+ 2 \* BRAND_TAP_PAD,/);
    expect(CHROME).not.toMatch(/<Pressable|onPress=/);
  });

  it('второй экран только у вещи; полароид товара не знает', () => {
    expect(CARD).toMatch(/\{item \? \(\s*<Animated\.View style=\{\[StyleSheet\.absoluteFill, infoPageStyle\]\}>\s*<CardInfoPage/);
    expect(CARD).toMatch(/FEED_CARD_POLAROID && item \? \(/);
  });

  it('GlassBand получает кадр из pictures_meta[idx] (та же ссылка), ключ — от общей формы предмета', () => {
    expect(CHROME).toMatch(/<GlassBand picture=\{picture\} blurhash=\{blurhash\} recyclingKey=\{subject\.recyclingKey\} \/>/);
    expect(CHROME).toMatch(/props\.kind === 'product' \? productPicture\(props\.product, idx\) : null/);
    expect(CHROME).toMatch(/recyclingKey: photoRecyclingKey\(product\.id, 'shop'\),/);
    expect(CHROME).toMatch(/recyclingKey: photoRecyclingKey\(item\.id\),/);
  });
});

describe('контракт карточки товара (types/shop.ts = schemas/shop.py)', () => {
  it('pictures — адреса, pictures_meta — мета: url, band_url, blurhash, w, h, band_h', () => {
    expect(TYPES).toContain('pictures: string[];');
    expect(TYPES).toContain('pictures_meta: ShopPicture[];');
    expect(TYPES).toContain('band_blur_url: string | null;');
    for (const field of ['url: string;', 'band_url: string | null;', 'blurhash: string | null;', 'w: number | null;', 'h: number | null;', 'band_h?: number | null;']) {
      expect(TYPES).toContain(field);
    }
    for (const field of ['has_sizes: boolean;', 'sizes_in_stock: string[];', 'photo_count: number;', 'status: ShopProductStatus;', 'store: ShopStoreBrief;', 'price: number;', 'group_key: string | null;']) {
      expect(TYPES).toContain(field);
    }
    // PG-enum бэка, верхний регистр.
    expect(TYPES).toMatch(/'ACTIVE' \| 'UNMAPPED' \| 'HIDDEN' \| 'SOLD_OUT'/);
    // Поля `old_price` в типе нет (D-0.25); упоминание в комментарии — не поле.
    expect(TYPES).not.toMatch(/old_price\??:/);
  });

  it('тип один: types/shopApi.ts реэкспортирует карточку, а не объявляет свою', () => {
    const API_TYPES = readFileSync(join(__dirname, '..', '..', '..', 'types', 'shopApi.ts'), 'utf8');
    expect(API_TYPES).toMatch(/export type \{ ShopPicture, ShopProductCard, ShopProductStatus, ShopStoreBrief \} from '\.\/shop';/);
    expect(API_TYPES).not.toMatch(/export interface ShopProductCard\b|export type ShopProductStatus\b|export interface ShopStoreBrief\b|ShopPictureMeta/);
    // Строчных статусов в коде мобилки нет: сравнение с `'active'` молча не совпало бы никогда.
    for (const rel of ['lib/shopApi.ts', 'lib/shopScreen.ts', 'screens/shop/ShopFeedScreen.tsx', 'screens/shop/ShopProductScreen.tsx', 'screens/shop/ShopStoreScreen.tsx']) {
      const src = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
      expect(src).not.toMatch(/'sold_out'|'unmapped'|status === 'active'|status: 'active'/);
    }
  });
});

describe('кадр товара: квадратный — целиком, остальные — как было (владелец 28.09)', () => {
  it('квадрат и шире — contain на фоне карточки; 3:4, вытянутый, без размеров и вещи — cover', () => {
    expect(cardPhotoFit('product', { w: 1200, h: 1200 })).toBe('contain'); // Эконика
    expect(cardPhotoFit('product', { w: 1600, h: 1200 })).toBe('contain');
    expect(cardPhotoFit('product', { w: 900, h: 1200 })).toBe('cover'); // 3:4, Спортмастер
    expect(cardPhotoFit('product', { w: 800, h: 1200 })).toBe('cover');
    expect(cardPhotoFit('product', { w: null, h: null })).toBe('cover');
    expect(cardPhotoFit('product', null)).toBe('cover');
    expect(cardPhotoFit('item')).toBe('cover');
  });
});
