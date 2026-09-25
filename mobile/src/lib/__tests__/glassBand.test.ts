/**
 * Стекло карточки (D-0.20, `lib/glassBand`): геометрия владельца, выбор режима полосы,
 * выравнивание серверной полосы с фото, цвет заливки и тема текста.
 *
 * Что здесь заперто и почему:
 *   1. ЧИСЛА ВЛАДЕЛЬЦА (144 / 40 / скрим 0,10 цвета ink) — и что их зеркала совпадают: альфа-маска
 *      `assets/glass-edge.png` (IHDR = 2×144), её генератор и серверная полоса `shop_media.py`
 *      (бэк режет полосу по тем же 144/600 и 40/600). Разъедутся — на шве появится ступенька.
 *   2. РЕЖИМ: три ступени. `image` только при `band_url` И размерах превью; без полосы, но с
 *      кадром — `blur` (клиент размывает сам кадр, D-0.20 фолбэк 21.09); вещь Даром (без
 *      `pictures[]`) всегда `wash`.
 *   3. ВЫРАВНИВАНИЕ: серверная полоса ложится на фото тем же масштабом, что `cover`+`top`, а не
 *      растягивается на 144 (при 3 pt блюра любой зум двоит силуэт на шве). Фото уже карточки
 *      (низ обрезан) → null → заливка.
 *   4. ЦВЕТ И ТЕМА: белый низ фото под скримом даёт светлую заливку и чернильный текст, чёрный —
 *      тёмную и белый; без хэша — скрим и белый текст (как под виньеткой).
 *   5. ФЛАГ: без `SHOP_FEED` карточка не меняется — под инфо-полосой виньетка, кроп фото по
 *      центру.
 */

import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  blurCacheKey,
  cardBand,
  cardPhotoPosition,
  GLASS_BAND_H,
  GLASS_BLUR_PT,
  GLASS_BLUR_SCRIM_ALPHA_NO_HASH,
  GLASS_EDGE_H,
  GLASS_LUMA_Y_FROM,
  GLASS_SCRIM_ALPHA,
  GLASS_SCRIM_RGB,
  GLASS_SERVER_BAND_FRACTION,
  GLASS_SERVER_CARD_H,
  GLASS_WASH_FALLBACK,
  GLASS_WASH_OPACITY,
  GLASS_WASH_OPACITY_NO_HASH,
  glassBandGeometry,
  glassBandMode,
  glassBlurScrimAlpha,
  glassWash,
  glassWashColor,
  glassWashRgb,
} from '../glassBand';
import { SHOP_FEED } from '../shopFeed';

const MOBILE = join(__dirname, '..', '..', '..');
const REPO = join(MOBILE, '..');

const B83 = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz#$%*+,-.:;=?@[]^_{|}~';
const enc = (value: number, len: number): string => {
  let out = '';
  let rest = value;
  for (let i = 0; i < len; i++) {
    out = B83.charAt(rest % 83) + out;
    rest = Math.floor(rest / 83);
  }
  return out;
};
/** Сплошной цвет: 1×1 компонента (флаг '0'), DC = сам цвет. */
const solid = (rgb: number): string => `00${enc(rgb, 4)}`;
const WHITE = solid(0xffffff);
const BLACK = solid(0x000000);

describe('числа владельца (2026-09-21) и их зеркала', () => {
  it('полоса 144, кромка 40, скрим ink на 10 %, серверная доля 144/600', () => {
    expect(GLASS_BAND_H).toBe(144);
    expect(GLASS_EDGE_H).toBe(40);
    expect(GLASS_SCRIM_ALPHA).toBe(0.1);
    expect(GLASS_SCRIM_RGB).toEqual([39, 33, 40]);
    expect(GLASS_SERVER_CARD_H).toBe(600);
    expect(GLASS_SERVER_BAND_FRACTION).toBeCloseTo(0.24, 10);
    expect(GLASS_LUMA_Y_FROM).toBeCloseTo(0.76, 10);
    // Заливка — стекло, не плита: чуть-чуть фото сквозь неё.
    expect(GLASS_WASH_OPACITY).toBeGreaterThan(0.85);
    expect(GLASS_WASH_OPACITY).toBeLessThan(1);
  });

  it('альфа-маска кромки — PNG ровно 2×GLASS_BAND_H, и генератор её знает те же числа', () => {
    const png = readFileSync(join(MOBILE, 'src', 'assets', 'glass-edge.png'));
    expect(png.subarray(0, 8)).toEqual(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
    expect(png.readUInt32BE(16)).toBe(2);
    expect(png.readUInt32BE(20)).toBe(GLASS_BAND_H);
    expect(png.readUInt8(25)).toBe(6); // RGBA: кромка живёт в альфе
    const script = readFileSync(join(MOBILE, 'scripts', 'glass-edge.py'), 'utf8');
    expect(script).toMatch(new RegExp(`GLASS_BAND_H = ${GLASS_BAND_H}\\b`));
    expect(script).toMatch(new RegExp(`GLASS_EDGE_H = ${GLASS_EDGE_H}\\b`));
  });

  const shopMedia = join(REPO, 'backend', 'app', 'services', 'shop_media.py');
  (existsSync(shopMedia) ? it : it.skip)('бэк режет полосу теми же числами (shop_media.py)', () => {
    // Скрим впекается в серверную полосу, второй раз на клиенте не кладётся — поэтому доля и
    // плотность обязаны совпадать буквально.
    const src = readFileSync(shopMedia, 'utf8');
    expect(src).toMatch(new RegExp(`CARD_HEIGHT_PT = ${GLASS_SERVER_CARD_H}\\b`));
    expect(src).toMatch(new RegExp(`BAND_HEIGHT_PT = ${GLASS_BAND_H}\\b`));
    expect(src).toMatch(new RegExp(`BAND_EDGE_PT = ${GLASS_EDGE_H}\\b`));
    expect(src).toMatch(/BAND_SCRIM_RGB = \(39, 33, 40\)/);
    expect(src).toMatch(/BAND_SCRIM_ALPHA = 0\.10\b/);
    expect(src).toMatch(/Image\.blend\(band, scrim, BAND_SCRIM_ALPHA\)/);
  });
});

describe('флаг SHOP_FEED', () => {
  it('без флага — виньетка и кроп по центру, ровно как сегодня', () => {
    expect(cardBand(false)).toBe('vignette');
    expect(cardPhotoPosition(false)).toBeUndefined();
  });

  it('с флагом — стекло и кроп сверху', () => {
    expect(cardBand(true)).toBe('glass');
    expect(cardPhotoPosition(true)).toBe('top');
  });

  it('вызов без аргумента читает боевой флаг', () => {
    expect(cardBand()).toBe(SHOP_FEED ? 'glass' : 'vignette');
    expect(cardPhotoPosition()).toBe(SHOP_FEED ? 'top' : undefined);
  });
});

describe('режим полосы', () => {
  it('вещь Даром без pictures[] — заливка', () => {
    expect(glassBandMode(null)).toBe('wash');
    expect(glassBandMode(undefined)).toBe('wash');
  });

  it('band_url с размерами превью — серверная полоса', () => {
    expect(glassBandMode({ band_url: 'https://s3/x-band.png', w: 1200, h: 1600 })).toBe('image');
  });

  it('band_url без размеров или без ссылки — заливка (полосу не выровнять с фото)', () => {
    expect(glassBandMode({ band_url: 'https://s3/x-band.png', w: null, h: null })).toBe('wash');
    expect(glassBandMode({ band_url: 'https://s3/x-band.png', w: 0, h: 1600 })).toBe('wash');
    expect(glassBandMode({ band_url: null, w: 1200, h: 1600 })).toBe('wash');
    expect(glassBandMode({ band_url: '', w: 1200, h: 1600 })).toBe('wash');
  });

  it('кадр есть, серверной полосы нет — блюрим сам кадр, а не кладём тёмную плиту', () => {
    const raw = { band_url: null, w: null, h: null, url: 'https://cdn.store/p1.jpg' };
    expect(glassBandMode(raw)).toBe('blur');
    // Полоса пришла, но без размеров превью: выровнять её нельзя, зато кадр под рукой.
    expect(glassBandMode({ ...raw, band_url: 'https://s3/x-band.png' })).toBe('blur');
    // Кадра нет вовсе (вещь Даром, старая запись избранного) — прежняя заливка.
    expect(glassBandMode({ band_url: null, w: null, h: null, url: null })).toBe('wash');
  });

  it('ключ кэша размытой копии ОТЛИЧАЕТСЯ от ключа фото: иначе блюр подменяет само фото', () => {
    // Регрессия симулятора 21.09: `expo-image` кэширует уже обработанный битмап по `cacheKey`,
    // и с ключом как у `Img` (адрес без query) карточка уезжала в блюр целиком.
    const url = 'https://cdn.store/p1.jpg?sig=abc';
    expect(blurCacheKey(url)).not.toBe(url.split('?')[0]);
    expect(blurCacheKey(url)).toBe(`https://cdn.store/p1.jpg#blur${GLASS_BLUR_PT}`);
    // Радиус в ключе: правка радиуса не должна подхватывать старую размытую копию.
    expect(blurCacheKey(url, 8)).not.toBe(blurCacheKey(url, 3));
  });

  it('скрим под клиентским блюром плотнее, когда хэша нет: белый текст должен читаться', () => {
    expect(glassBlurScrimAlpha(WHITE)).toBe(GLASS_SCRIM_ALPHA);
    expect(glassBlurScrimAlpha(null)).toBe(GLASS_BLUR_SCRIM_ALPHA_NO_HASH);
    expect(GLASS_BLUR_SCRIM_ALPHA_NO_HASH).toBeGreaterThan(GLASS_SCRIM_ALPHA);
    // Это всё ещё стекло, а не плита: плотнее заливки без хэша быть не должно.
    expect(GLASS_BLUR_SCRIM_ALPHA_NO_HASH).toBeLessThan(GLASS_WASH_OPACITY_NO_HASH);
  });
});

describe('выравнивание серверной полосы с фото (cover + top)', () => {
  const card = { width: 362, height: 598 };
  const packshot = { band_url: 'https://s3/x-band.png', w: 1200, h: 1600 };

  it('пэкшот 3:4 на карточке колоды: масштаб по высоте, полоса по центру, низ к низу', () => {
    const g = glassBandGeometry(card, packshot);
    expect(g).not.toBeNull();
    const s = card.height / packshot.h;
    expect(g?.width).toBeCloseTo(packshot.w * s, 6);
    expect(g?.left).toBeCloseTo((card.width - packshot.w * s) / 2, 6);
    // Нижние 20 % фото (round(1600 × 0,2) = 320 px) тем же масштабом: ~120 pt, не 144.
    expect(g?.height).toBeCloseTo(Math.round(packshot.h * GLASS_SERVER_BAND_FRACTION) * s, 6);
    expect(g?.height).toBeLessThan(GLASS_BAND_H);
    expect(g?.left).toBeLessThanOrEqual(0);
  });

  it('band_h из контракта перебивает зеркальную долю', () => {
    const g = glassBandGeometry(card, { ...packshot, band_h: 400 });
    expect(g?.height).toBeCloseTo(400 * (card.height / packshot.h), 6);
  });

  it('фото уже карточки (9:16): cover режет низ, полоса ниже кромки — null', () => {
    expect(glassBandGeometry(card, { band_url: 'https://s3/y-band.png', w: 1080, h: 1920 })).toBeNull();
  });

  it('карточка избранного 4:3 — любое портретное фото уже её, всегда null', () => {
    expect(glassBandGeometry({ width: 362, height: 271 }, packshot)).toBeNull();
  });

  it('карточка не измерена или размеров нет — null, без исключений', () => {
    expect(glassBandGeometry({ width: 0, height: 0 }, packshot)).toBeNull();
    expect(glassBandGeometry(card, { band_url: 'x', w: null, h: null })).toBeNull();
    expect(glassBandGeometry(card, { band_url: 'x', w: 1200, h: 0 })).toBeNull();
  });
});

describe('цвет заливки', () => {
  it('белый низ под скримом 10 % — светлая заливка', () => {
    expect(glassWashRgb([255, 255, 255])).toEqual([233, 233, 234]);
    expect(glassWashColor(WHITE)).toBe('rgb(233,233,234)');
  });

  it('чёрный низ — тёмная заливка', () => {
    expect(glassWashColor(BLACK)).toBe('rgb(4,3,4)');
  });

  it('декодер blurhash считает в ЛИНЕЙНОМ пространстве: серый даёт 0,216, а не 0,5', () => {
    // Замок переехал из `bandLuma.test.ts` (снят вместе с функцией яркости 21.09): сам декодер
    // жив, его считает заливка. Уберут sRGB→linear — серый уедет к середине, и заливка
    // половины ленты поменяет тон.
    const grey = glassWashRgb([128, 128, 128]);
    expect(glassWashColor(solid(0x808080))).toBe(`rgb(${grey.join(',')})`);
    expect(grey[0]).toBeGreaterThan(110);
    expect(grey[0]).toBeLessThan(130);
  });

  it('без хэша (легаси, избранное) — заливка скримом, как под виньеткой', () => {
    expect(glassWashColor(null)).toBe(GLASS_WASH_FALLBACK);
    expect(glassWashColor('битый')).toBe(GLASS_WASH_FALLBACK);
    expect(GLASS_WASH_FALLBACK).toBe('rgb(39,33,40)');
  });

  it('плотность заливки: по хэшу стекло 92 %, без хэша плато виньетки 66 %', () => {
    // Скрим на 92 % был бы чёрной плитой на полкарточки 4:3 (симулятор 2026-09-21, избранное).
    expect(glassWash(WHITE)).toEqual({ color: 'rgb(233,233,234)', opacity: GLASS_WASH_OPACITY });
    expect(glassWash(null)).toEqual({ color: GLASS_WASH_FALLBACK, opacity: GLASS_WASH_OPACITY_NO_HASH });
    expect(glassWash('битый').opacity).toBe(GLASS_WASH_OPACITY_NO_HASH);
    expect(GLASS_WASH_OPACITY_NO_HASH).toBe(0.66);
  });

  it('темы текста в модуле больше нет: она одна на все карточки (владелец 21.09)', () => {
    // Снято целиком: `glassPlan` выбирал тему подписи по яркости blurhash'а, и соседние
    // карточки печатались разными цветами. Теперь тема живёт константой в `CardChrome`.
    const src = readFileSync(join(MOBILE, 'src', 'lib', 'glassBand.ts'), 'utf8');
    expect(src).not.toMatch(/bandThemeFor|blurhashBandLuma/);
    expect(src).not.toMatch(/export function glassPlan|export function srgbLuma/);
    expect(src).not.toMatch(/GLASS_TITLE_X_TO/);
  });
});
