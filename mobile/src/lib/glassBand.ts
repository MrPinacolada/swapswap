/**
 * Стекло карточки (D-0.20, спек `docs/research/shop-transition-2026-09-18/08-ui-final.md` §2.2,
 * обход `14-walkthrough.html` §7): одна карточка на три ленты. Нижняя полоса карточки — само фото
 * под тёмным стеклом: блюр 3 pt, скрим `rgba(39,33,40,0.10)`, высота 144 pt, верхняя кромка мягкая
 * 40 pt (альфа 0 → 1). Растровая виньетка (`assets/card-vignette.png`) под флагом `SHOP_FEED`
 * уходит; без флага карточка не меняется ни на пиксель.
 *
 * ПОЧЕМУ БЕЗ БЛЮРА НА КЛИЕНТЕ. На линиях 0.1.0/0.1.1 нет `expo-blur`, а в колоде живой блюр
 * дорог даже там, где он есть. Поэтому полосу считает бэк: воркер `shop_media.make_band_png`
 * режет нижние `BAND_HEIGHT_PT/CARD_HEIGHT_PT` (144/600) превью, размывает, кладёт скрим и
 * альфа-кромку, и карточка получает её ссылкой `band_url` в `pictures[]`. Скрим В ПОЛОСЕ УЖЕ
 * ЕСТЬ — второй раз на клиенте не кладём (10 % + 10 % дали бы 19 %).
 *
 * ДВА РЕЖИМА `GlassBand`:
 *   - `image` — есть `band_url` и размеры превью `w`/`h`: серверная полоса рисуется одним
 *     `expo-image`, ВЫРОВНЕННО с фото (тот же масштаб и сдвиг, что у `cover`+`top`, см.
 *     `glassBandGeometry`). Растянуть её на 144 нельзя: при 3 pt блюра стекло почти прозрачно, и
 *     любой зум (даже 5 %) двоит силуэт на шве. Цена выравнивания — высота полосы на экране
 *     равна `24 % × высота фото`: опора бэка 600 pt = живая карточка колоды, так что ~144.
 *   - `wash` — у вещей Даром (на старте у всех) полосы с бэка нет: заливка цветом низа фото из
 *     blurhash'а с тем же скримом 10 %, ровно 144 pt с кромкой 40 pt. Кромка — альфа-маска
 *     `assets/glass-edge.png` (2×144, `scripts/glass-edge.py`), покрашенная через `tintColor`:
 *     одно `expo-image`, без градиентного модуля.
 *
 * ТЕМА ТЕКСТА ЗДЕСЬ НЕ ЖИВЁТ (снято 21.09). Раньше она выбиралась по яркости blurhash'а области
 * полосы — своя для заголовка и своя для пилюли; владелец снял это целиком: цвет подписи и кнопок
 * не должен меняться от карточки к карточке. Тема одна и тёмная, `CardChrome.FIXED_TONE`.
 */

import { blurhashBandColor } from './bandLuma';
import { SHOP_FEED } from './shopFeed';

// ── Геометрия владельца (2026-09-21), в pt карточки ────────────────────────────────────────────

/** Высота полосы фолбэка на экране. */
export const GLASS_BAND_H = 144;
/** Высота мягкой кромки (альфа 0 → 1) от верха полосы. */
export const GLASS_EDGE_H = 40;
/** Блюр полосы. Серверную считает бэк тем же числом (`shop_media.BAND_BLUR_PT`); клиентская
 *  ступень (`blur`) передаёт его в `blurRadius` у `expo-image`. */
export const GLASS_BLUR_PT = 3;
/** Тёмный скрим над стеклом: цвет `ink` и плотность. Те же числа впекает `shop_media`. */
export const GLASS_SCRIM_RGB: readonly [number, number, number] = [39, 33, 40];
export const GLASS_SCRIM_ALPHA = 0.1;

/** Опорная высота карточки, в масштабе которой бэк режет полосу (`shop_media.CARD_HEIGHT_PT`). */
export const GLASS_SERVER_CARD_H = 600;
/** Доля высоты превью, которую занимает серверная полоса (144/600 = 0,24). Клиент мирит это
 *  число с бэком руками; `ShopPicture.band_h` в контракте переопределяет его точной высотой. */
export const GLASS_SERVER_BAND_FRACTION = GLASS_BAND_H / GLASS_SERVER_CARD_H;

/** Плотность заливки в `wash`-режиме: не сплошная плита, а стекло, сквозь которое чуть видно
 *  фото. Текст при этом стоит на устойчивом цвете: 8 % фото яркость почти не двигают. */
export const GLASS_WASH_OPACITY = 0.92;
/** Плотность заливки БЕЗ blurhash'а (легаси-вещи, избранное до расширения контракта): цвет
 *  низа фото неизвестен, заливка — скрим, и на 92 % это была бы чёрная плита на полкарточки
 *  (симулятор 2026-09-21, избранное 4:3). Поэтому плато прежней виньетки, 0,66: фото видно, текст
 *  белый, как под ней. */
export const GLASS_WASH_OPACITY_NO_HASH = 0.66;

/** Скрим НАД клиентским блюром (`blur`-режим). В серверную полосу он уже впечён, здесь его
 *  кладёт клиент — теми же числами, второй раз поверх серверной не кладём (10 % + 10 % = 19 %). */
export const GLASS_BLUR_SCRIM = `rgb(${GLASS_SCRIM_RGB.join(',')})`;
/**
 * Плотность скрима под клиентским блюром, когда blurhash'а НЕТ (у необработанного кадра его и не
 * бывает: считает тот же воркер). Текст на карточке всегда белый (тема одна, 21.09), а белый на
 * 10 % скрима поверх светлого пэкшота нечитаем (≈1.1:1) — поэтому подложка плотнее: фото
 * по-прежнему видно, но текст стоит на устойчивом тоне.
 */
export const GLASS_BLUR_SCRIM_ALPHA_NO_HASH = 0.4;

/** Область blurhash'а, по которой считается цвет заливки: нижние 20 % кадра, как у серверной
 *  полосы. */
export const GLASS_LUMA_Y_FROM = 1 - GLASS_SERVER_BAND_FRACTION;

// ── Переключатель ──────────────────────────────────────────────────────────────────────────────

/**
 * Владелец 28.09, после выката Shop: стекла под подписью карточки больше нет — ни полосой во
 * всю ширину низа, ни плашками по форме текста. У обуви предмет стоит внизу кадра и уходил под
 * размытие (Эконика). `true` вернёт прежнюю полосу `GlassBand`.
 */
export const CARD_TEXT_GLASS = false;

/**
 * Владелец 28.09: вместо полосы — у блока «бренд + название» и у «Подробнее» своя подложка из
 * блюра без тонировки (`feed/BlurBackdrop`), по форме самого элемента: у кнопки пилюля без
 * обводки, у текста его блок. `false` — подложек нет.
 */
export const CARD_TEXT_BLUR = true;
/** Блюр подложки названия и кнопки: 3 pt полосы на такой площади не видно (симулятор 28.09),
 *  нужен матовый вид. */
export const TEXT_BLUR_PT = 20;

/**
 * Владелец 28.09: КВАДРАТНЫЙ кадр товара на карточке не режется. Такой кадр (Эконика отдаёт
 * пэкшоты 1800×1800) в вытянутой карточке под `cover` терял нос и пятку обуви — теперь он
 * вписывается целиком (`contain`) на фоне карточки. Размытых полей под ним нет (владелец их
 * снял тем же днём). Остальные кадры — `cover`, как было: владелец просил вернуть их как есть. Решает форма КАДРА, а не магазин:
 * так любой новый магазин с квадратными пэкшотами попадает сюда сам, без списка на клиенте.
 * `false` — все кадры снова `cover`.
 */
export const CARD_PRODUCT_CONTAIN = true;
/** С какой пропорции (ширина / высота превью) кадр считается квадратным. 3:4 (0,75) — нет. */
export const SQUARE_PHOTO_MIN_ASPECT = 0.9;

/** Как кадр ложится в карточку: квадратный кадр товара — целиком на фоне карточки, всё
 *  остальное (вещи Даром, вытянутые кадры, кадр без размеров превью) — `cover`, как раньше. */
export function cardPhotoFit(
  kind: 'item' | 'product',
  frame?: { w: number | null; h: number | null } | null,
): 'cover' | 'contain' {
  if (kind !== 'product' || !CARD_PRODUCT_CONTAIN || !frame?.w || !frame.h) return 'cover';
  return frame.w / frame.h >= SQUARE_PHOTO_MIN_ASPECT ? 'contain' : 'cover';
}

export type CardBand = 'vignette' | 'glass';

/** Что лежит под инфо-полосой карточки: без флага растровая виньетка, как сегодня. */
export function cardBand(shopFeed: boolean = SHOP_FEED): CardBand {
  return shopFeed ? 'glass' : 'vignette';
}

/** Кроп фото на карточке: под флагом сверху (`contentPosition: 'top'`, спек §2.2: студийные
 *  пэкшоты держат голову у верхнего края, для вещей Даром это тоже безопасно); без флага
 *  `undefined` — дефолт `expo-image` (центр), ровно как сегодня. */
export function cardPhotoPosition(shopFeed: boolean = SHOP_FEED): 'top' | undefined {
  return shopFeed ? 'top' : undefined;
}

// ── Режим полосы ───────────────────────────────────────────────────────────────────────────────

export type GlassBandMode = 'image' | 'blur' | 'wash';

/** Минимум, что нужно знать о фото для полосы (подмножество `ShopPicture`). `url` — сам кадр:
 *  по нему рисуется клиентская полоса, пока серверной нет. */
export interface GlassPicture {
  band_url: string | null;
  w: number | null;
  h: number | null;
  band_h?: number | null;
  url?: string | null;
}

/**
 * Три ступени, от лучшей к худшей (владелец 21.09):
 *
 *   1. `image` — серверная полоса (`band_url` + размеры превью). Самая дешёвая для телефона:
 *      готовая картинка, блюр посчитан один раз на бэке, выровнена с фото пиксель в пиксель.
 *   2. `blur` — полосы ещё нет (кадр не обработан или обработка ленивая), но есть сам кадр:
 *      рисуем ЕГО ЖЕ с `blurRadius` в обрезанном контейнере. Это фильтр КАРТИНКИ в пайплайне
 *      `expo-image`, а не блюр экрана, поэтому работает и на Android, где `expo-blur` не блюрит
 *      вовсе («This package only supports iOS», README пакета), и считается один раз при декоде.
 *   3. `wash` — кадра нет (вещи Даром, старые записи избранного): прежняя заливка цветом из
 *      blurhash'а, а без него тёмный скрим. Та самая виньетка, и она остаётся последним рубежом.
 *
 * Цена второй ступени, честно: верхняя кромка блюра РЕЗКАЯ. Мягкая кромка требует альфа-маски на
 * слое с фото, а масок в RN нет (ни masked-view, ни svg, ни skia в проекте нет, и новый нативный
 * модуль убил бы линии 0.1.0/0.1.1). Смягчён только скрим — тем же `glass-edge.png`. При блюре
 * 3 pt шов читается как смена резкости, и живёт он до первой обработки кадра.
 */
export function glassBandMode(picture: GlassPicture | null | undefined): GlassBandMode {
  if (!picture) return 'wash';
  const { band_url: band, w, h, url } = picture;
  if (band && w != null && h != null && w > 0 && h > 0) return 'image';
  return url ? 'blur' : 'wash';
}

export interface GlassBandGeometry {
  left: number;
  width: number;
  height: number;
}

/**
 * Где на карточке `card` (W×H pt) лежит серверная полоса фото `w×h` px, чтобы совпасть с самим
 * фото, отрисованным `cover` + `top`: масштаб `s = max(W/w, H/h)`, фото по центру по горизонтали,
 * прижато к верху. Полоса — нижние `band_h` px фото, её низ совпадает с низом фото.
 *
 * null — полосу так не нарисовать: карточка ещё не измерена, размеров нет, или фото УЖЕ кадра
 * (`w/h < W/H`): тогда `cover` режет ему низ, и серверная полоса (низ фото) стоит ниже карточки
 * целиком или частично. Так у всех портретных фото в избранном (карточка 4:3) — там заливка.
 */
export function glassBandGeometry(
  card: { width: number; height: number },
  picture: GlassPicture,
): GlassBandGeometry | null {
  const { width: W, height: H } = card;
  const { w, h } = picture;
  if (!(W > 0 && H > 0) || w == null || h == null || !(w > 0 && h > 0)) return null;
  // Фото уже карточки → cover по ширине, низ фото за кромкой карточки.
  if (w * H < h * W) return null;
  const s = H / h;
  const width = w * s;
  const bandPx = picture.band_h ?? Math.round(h * GLASS_SERVER_BAND_FRACTION);
  return { left: (W - width) / 2, width, height: bandPx * s };
}

// ── Цвет заливки и тема текста ─────────────────────────────────────────────────────────────────

/** Цвет `wash`-режима без blurhash'а (легаси-вещи, избранное до расширения контракта): сам
 *  скрим, то есть тёмное стекло → белый текст, как под виньеткой. */
export const GLASS_WASH_FALLBACK = `rgb(${GLASS_SCRIM_RGB.join(',')})`;

/** sRGB-байты → цвет заливки: средний цвет низа фото под скримом 10 % (`blend`, как
 *  `Image.blend` на бэке), строкой для `tintColor`. */
export function glassWashRgb(rgb: [number, number, number]): [number, number, number] {
  const a = GLASS_SCRIM_ALPHA;
  return [
    Math.round(rgb[0] * (1 - a) + GLASS_SCRIM_RGB[0] * a),
    Math.round(rgb[1] * (1 - a) + GLASS_SCRIM_RGB[1] * a),
    Math.round(rgb[2] * (1 - a) + GLASS_SCRIM_RGB[2] * a),
  ];
}

/** Цвет заливки по blurhash'у кадра (нижние 20 %, вся ширина). Битый/пустой хэш → скрим. */
export function glassWashColor(blurhash: string | null | undefined): string {
  const rgb = blurhashBandColor(blurhash, GLASS_LUMA_Y_FROM);
  if (!rgb) return GLASS_WASH_FALLBACK;
  return `rgb(${glassWashRgb(rgb).join(',')})`;
}

/** Цвет и плотность заливки одним вызовом: по хэшу — цвет низа фото на 92 %, без хэша — скрим
 *  на плато виньетки (см. `GLASS_WASH_OPACITY_NO_HASH`). */
export function glassWash(blurhash: string | null | undefined): { color: string; opacity: number } {
  const rgb = blurhashBandColor(blurhash, GLASS_LUMA_Y_FROM);
  if (!rgb) return { color: GLASS_WASH_FALLBACK, opacity: GLASS_WASH_OPACITY_NO_HASH };
  return { color: `rgb(${glassWashRgb(rgb).join(',')})`, opacity: GLASS_WASH_OPACITY };
}

/**
 * Ключ кэша размытой копии кадра. ОБЯЗАН отличаться от ключа самого фото (`Img`: адрес без
 * query): `expo-image` кэширует результат ПОСЛЕ обработки, и с общим ключом размытая полоса
 * подменяет собой фото — карточка уезжает в блюр целиком (симулятор 21.09). Радиус в ключе,
 * чтобы правка радиуса не подхватывала старую копию.
 */
export function blurCacheKey(url: string, radius: number = GLASS_BLUR_PT): string {
  return `${url.split('?')[0]}#blur${radius}`;
}

/** Плотность скрима над клиентским блюром: авторские 10 % там, где тема текста выбрана по хэшу,
 *  и плотнее там, где хэша нет (см. `GLASS_BLUR_SCRIM_ALPHA_NO_HASH`). */
export function glassBlurScrimAlpha(blurhash: string | null | undefined): number {
  return blurhashBandColor(blurhash, GLASS_LUMA_Y_FROM)
    ? GLASS_SCRIM_ALPHA
    : GLASS_BLUR_SCRIM_ALPHA_NO_HASH;
}

/**
 * ЗДЕСЬ БЫЛ `glassPlan` — выбор темы подписи по яркости blurhash'а (своя для заголовка и для
 * пилюли «Подробнее», с поправкой на скрим). Снят 21.09 по решению владельца: тема подписи
 * теперь ОДНА на все карточки и все ленты (`CardChrome.FIXED_TONE`), потому что менявшийся от
 * карточки к карточке цвет текста и кнопок читался как дефект, а не как адаптация.
 *
 * Что осталось от механизма: `glassWash*` — цвет самой заливки (это не тема текста, а подложка),
 * и `glassBandMode` — какая из трёх ступеней полосы рисуется.
 */
