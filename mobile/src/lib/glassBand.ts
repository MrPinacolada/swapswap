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
 * ТЕМА ТЕКСТА. В обходе на светлых пэкшотах текст чернильный (`.fc.glass` без `.dark`), белый
 * только на тёмном стекле: при скриме 10 % белое на белом пэкшоте нечитаемо (≈1.1:1). Поэтому
 * тема, как и прежде, идёт по яркости blurhash'а, но области ПОЛОСЫ (нижние 20 %), а не нижних
 * 38 % под виньетку; в `wash`-режиме — по цвету самой заливки.
 */

import type { BandTheme } from './bandLuma';
import { bandThemeFor, blurhashBandColor, blurhashBandLuma } from './bandLuma';
import { SHOP_FEED } from './shopFeed';

// ── Геометрия владельца (2026-09-21), в pt карточки ────────────────────────────────────────────

/** Высота полосы фолбэка на экране. */
export const GLASS_BAND_H = 144;
/** Высота мягкой кромки (альфа 0 → 1) от верха полосы. */
export const GLASS_EDGE_H = 40;
/** Блюр серверной полосы. Здесь только для документации: считает бэк. */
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

/** Область blurhash'а, по которой считаются цвет заливки и тема текста: нижние 20 % кадра, как у
 *  серверной полосы. Заголовок и чипы лежат в левых 70 %, пилюля «Подробнее» — в правых 30 %. */
export const GLASS_LUMA_Y_FROM = 1 - GLASS_SERVER_BAND_FRACTION;
export const GLASS_TITLE_X_TO = 0.7;

// ── Переключатель ──────────────────────────────────────────────────────────────────────────────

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

export type GlassBandMode = 'image' | 'wash';

/** Минимум, что нужно знать о фото для серверной полосы (подмножество `ShopPicture`). */
export interface GlassPicture {
  band_url: string | null;
  w: number | null;
  h: number | null;
  band_h?: number | null;
}

/** `image`, если у фото есть серверная полоса И размеры превью (без них полосу не выровнять с
 *  фото — см. шапку); иначе `wash`. Вещи Даром приходят без `pictures[]` вовсе → `wash`. */
export function glassBandMode(picture: GlassPicture | null | undefined): GlassBandMode {
  if (!picture?.band_url) return 'wash';
  const { w, h } = picture;
  return w != null && h != null && w > 0 && h > 0 ? 'image' : 'wash';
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

/** Относительная яркость sRGB-цвета (Rec.709 в линейном пространстве), как у `blurhashBandLuma`. */
export function srgbLuma(rgb: readonly [number, number, number]): number {
  const lin = (byte: number, v = byte / 255): number =>
    v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  return 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2]);
}

/** Яркость области фото ПОД скримом: скрим смешивается в линейном пространстве той же долей. */
function scrimmedLuma(luma: number): number {
  return luma * (1 - GLASS_SCRIM_ALPHA) + srgbLuma(GLASS_SCRIM_RGB) * GLASS_SCRIM_ALPHA;
}

export interface GlassPlan {
  mode: GlassBandMode;
  /** Цвет заливки `wash`-режима (в `image` не рисуется, но считается: полоса может не
   *  выровняться с фото после замера карточки и упасть в заливку). */
  wash: string;
  /** Тема заголовка и чипов (левые 70 % полосы). */
  theme: BandTheme;
  /** Тема пилюли «Подробнее» (правые 30 %): в `wash` совпадает с `theme`, заливка одна. */
  pillTheme: BandTheme;
}

/** Всё, что карточке нужно знать о полосе текущего кадра, одним вызовом (мемоизировать по
 *  `picture` + `blurhash`). */
export function glassPlan(
  picture: GlassPicture | null | undefined,
  blurhash: string | null | undefined,
): GlassPlan {
  const mode = glassBandMode(picture);
  const wash = glassWashColor(blurhash);
  if (mode === 'wash') {
    const rgb = blurhashBandColor(blurhash, GLASS_LUMA_Y_FROM);
    // Нет хэша → заливка скримом, тёмная: `bandThemeFor(null)` даёт то же самое, но явно честнее.
    const theme = rgb ? bandThemeFor(srgbLuma(glassWashRgb(rgb))) : 'dark';
    return { mode, wash, theme, pillTheme: theme };
  }
  const title = blurhashBandLuma(blurhash, GLASS_LUMA_Y_FROM, GLASS_TITLE_X_TO);
  const pill = blurhashBandLuma(blurhash, GLASS_LUMA_Y_FROM, 1, 1, GLASS_TITLE_X_TO);
  return {
    mode,
    wash,
    theme: bandThemeFor(title === null ? null : scrimmedLuma(title)),
    pillTheme: bandThemeFor(pill === null ? null : scrimmedLuma(pill)),
  };
}
