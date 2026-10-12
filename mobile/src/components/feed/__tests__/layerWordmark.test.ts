/**
 * Имена трёх лент (D-0.27) и их место в шапке ленты, шторке и избранном.
 *
 * Этот jest компонентов не рендерит (см. jest.config.js — не jest-expo), поэтому «рендерит три
 * варианта с правильными accessibilityLabel» проверяется двумя способами: словами и метриками из
 * `lib/layerWordmark` (чистые функции) и ассертами по ИСХОДНИКУ компонента (приём из
 * `feedCard.test.ts`): какой лейбл идёт диктору, какие цвета у второго слова, что Kids
 * переиспользован, а не скопирован.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  LAYER_CAPTION,
  LAYER_LABEL,
  LAYER_SHEET_ORDER,
  LAYER_SIZE,
  LAYER_WORDMARK_SIZE,
  layerWordmarkLabel,
  layerWordmarkMetrics,
} from '../../../lib/layerWordmark';
import { FEED_POSITIONS } from '../../../lib/shopFeed';

const read = (rel: string): string => {
  const text = readFileSync(join(__dirname, '..', rel), 'utf8');
  // Промах по пути (файл переименовали) обязан упасть, а не тихо пройти пустой строкой.
  expect(text.length).toBeGreaterThan(0);
  return text;
};

const WORDMARK = read('LayerWordmark.tsx');
const SHEET = read('KidsLayerSheet.tsx');
const FEED = read('../../screens/feed/FeedScreen.tsx');
const TRAY = read('../../screens/favorites/FavoritesTray.tsx');

/** Запрещённые слова копии (спек §0) и длинное тире. */
const BANNED = /сосед|рядом|в твоём районе|матч|—/i;

describe('имена лент', () => {
  it('три имени, одно на позицию, диктору целиком', () => {
    expect(layerWordmarkLabel('main')).toBe('SWAP Shop');
    expect(layerWordmarkLabel('kids')).toBe('SWAP Kids');
    expect(layerWordmarkLabel('free')).toBe('SWAP Даром');
    for (const p of FEED_POSITIONS) expect(LAYER_LABEL[p]).toMatch(/^SWAP /);
  });

  it('Kids читается так же, как его собственный вордмарк', () => {
    const kids = read('../kids/KidsIdentity.tsx');
    expect(kids).toMatch(/accessibilityLabel="SWAP Kids"/);
    expect(layerWordmarkLabel('kids')).toBe('SWAP Kids');
  });

  it('подписи шторки без запрещённых слов и без длинного тире', () => {
    for (const p of FEED_POSITIONS) {
      expect(LAYER_CAPTION[p]).not.toMatch(BANNED);
      expect(LAYER_LABEL[p]).not.toMatch(BANNED);
    }
    expect(LAYER_CAPTION.main).toBe('Одежда из магазинов, покупка у магазина');
    expect(LAYER_CAPTION.kids).toBe('Детское от магазинов');
    expect(LAYER_CAPTION.free).toBe('Вещи от людей, бесплатно за баллы');
  });

  it('порядок строк шторки: Shop, Kids, Даром', () => {
    expect(LAYER_SHEET_ORDER).toEqual(['main', 'kids', 'free']);
  });
});

describe('метрики', () => {
  it('кегли: 21 лента / 19 шторка / 16 приложение / 14 секции, дефолт — лента', () => {
    expect(LAYER_SIZE).toEqual({ feed: 21, sheet: 19, accessory: 16, section: 14 });
    expect(LAYER_WORDMARK_SIZE).toBe(21);
  });

  it('строка масштабируется как KidsWordmark (26/21 интерлиньяж, −0,6/21 трекинг)', () => {
    const m21 = layerWordmarkMetrics(21);
    expect(m21.fontSize).toBe(21);
    expect(m21.lineHeight).toBe(26);
    expect(m21.letterSpacing).toBeCloseTo(-0.6);
    const m16 = layerWordmarkMetrics(16);
    expect(m16.lineHeight).toBe(Math.round((26 * 16) / 21));
    expect(m16.letterSpacing).toBeCloseTo((-0.6 * 16) / 21);
  });

  it('ярлык Shop: высота ≈0,88 кегля (владелец 22.09 «побольше по вертикали»), текст ≈0,62, паддинг 0 7, радиус 5', () => {
    // Числа из критики §1: ≈16 при 21, ≈12 при 16, ≈11 при 14.
    expect(layerWordmarkMetrics(21).tag.height).toBe(18);
    expect(layerWordmarkMetrics(16).tag.height).toBe(14);
    expect(layerWordmarkMetrics(14).tag.height).toBe(12);
    expect(layerWordmarkMetrics(21).tag.paddingHorizontal).toBe(7);
    expect(layerWordmarkMetrics(14).tag.paddingHorizontal).toBe(5);
    for (const size of Object.values(LAYER_SIZE)) {
      const { tag } = layerWordmarkMetrics(size);
      expect(tag.height).toBe(Math.round(0.88 * size));
      expect(tag.fontSize).toBe(Math.round(0.62 * size));
      expect(tag.fontSize).toBeLessThan(tag.height);
      // Поля пропорциональны кеглю: 7 при 21 pt, 5 при 14 pt (владелец 22.09).
      expect(tag.paddingHorizontal).toBe(Math.round(0.33 * size));
      expect(tag.borderRadius).toBe(5);
      // Ярлык поднимается к базовой линии, а не опускается под неё.
      expect(tag.translateY).toBeLessThanOrEqual(0);
    }
  });
});

describe('компонент LayerWordmark', () => {
  it('Kids переиспользует KidsWordmark, а не копирует буквы', () => {
    expect(WORDMARK).toMatch(/import \{ KidsWordmark \} from '\.\.\/kids\/KidsIdentity'/);
    expect(WORDMARK).toMatch(/position === 'kids'\) return <KidsWordmark size=\{size\} \/>/);
    expect(WORDMARK).not.toMatch(/KIDS_LETTERS|#C7901B|#F4707E/);
  });

  it('SWAP чернилами, «Даром» в accentDeep спаном, «Shop» белым на графите btnBg', () => {
    expect(WORDMARK).toMatch(/word: \{ fontFamily: font\.display, color: color\.ink \}/);
    expect(WORDMARK).toMatch(/free: \{ color: color\.accentDeep \}/);
    expect(WORDMARK).toMatch(/SWAP <Text style=\{styles\.free\}>Даром<\/Text>/);
    expect(WORDMARK).toMatch(/tag: \{ backgroundColor: color\.btnBg \}/);
    expect(WORDMARK).toMatch(/tagText: \{ fontFamily: font\.display, color: color\.white, letterSpacing: 0 \}/);
    // Зелёный остаётся диску «Отдать» (DESIGN.md: единственная роль зелёного).
    expect(WORDMARK).not.toMatch(/color\.give/);
  });

  it('ярлык — коробка на базовой линии, не пилюля', () => {
    expect(WORDMARK).toMatch(/row: \{ flexDirection: 'row', alignItems: 'baseline' \}/);
    expect(WORDMARK).toMatch(/translateY: m\.tag\.translateY/);
    expect(WORDMARK).not.toMatch(/radius\.pill/);
  });

  it('диктору — одно имя на вариант', () => {
    expect(WORDMARK).toMatch(/const label = layerWordmarkLabel\(position\)/);
    // Даром: лейбл на самом Text; Shop: `accessible` собирает слово и ярлык в один элемент.
    expect(WORDMARK.match(/accessibilityLabel=\{label\}/g)?.length).toBe(2);
    expect(WORDMARK).toMatch(/<View style=\{styles\.row\} accessible accessibilityLabel=\{label\}>/);
  });

  it('каретка ⌄ остаётся снаружи, в Screen', () => {
    // Комментарий шапки про каретку говорит; иконки и глифа в разметке нет.
    expect(WORDMARK).not.toMatch(/Ionicons|name="chevron|>⌄</);
  });
});

describe('шапка ленты (FeedScreen)', () => {
  it('без флага заголовок тот же, что сегодня: развилка через feedHeader', () => {
    // Сама развилка заперта в store/__tests__/feedPosition.test.ts (`feedHeader`): без флага
    // `{ title: 'Лента', accessory: 'none' }` и `{ title: undefined, accessory: 'kids' }`.
    // REL: второй аргумент — живой Shop; при выключенном клиентском флаге он false, как раньше.
    expect(FEED).toMatch(/const header = feedHeader\(feedPosition, shopLive\)/);
    expect(FEED).toMatch(/title=\{header\.title\}/);
    // D-169: с живым Shop имя ленты стоит в переключателе «своп в шапке», каретки и
    // нажимаемого кластера у Screen нет; без Shop — прежний заголовок с кареткой.
    // Аналитика v2: имя в шапке ведёт в ту же смену позиции, помеченную `via: 'header'`.
    expect(FEED).toMatch(
      /header\.accessory === 'layer' \? \(\s*<FeedSwitcher\s+position=\{feedPosition\}\s+onPick=\{pickFromHeader\}\s+onActivePress=\{openLayers\}\s+onLeave=\{onLeave\}\s*\/>/,
    );
    expect(FEED).toMatch(/\(next: FeedPosition\) => switchPosition\(next, 'header'\)/);
    expect(FEED).toMatch(/onTitlePress=\{header\.accessory === 'layer' \? undefined : openLayers\}/);
    expect(FEED).toMatch(/header\.accessory === 'kids' \? \(\s*<KidsWordmark \/>/);
    // Старой захардкоженной развилки больше нет — иначе две правды о заголовке.
    expect(FEED).not.toMatch(/title=\{kids \? undefined : 'Лента'\}/);
  });

  it('шторка получает позицию, а не булево', () => {
    expect(FEED).toMatch(
      /<KidsLayerSheet\s+ref=\{layerRef\}\s+position=\{feedPosition\}\s+onPick=\{pickFromSheet\}\s+shopFeed=\{shopLive\}\s+\/>/,
    );
    expect(FEED).toMatch(/\(next: FeedPosition\) => switchPosition\(next, 'sheet'\)/);
  });
});

describe('шторка выбора ленты (KidsLayerSheet)', () => {
  it('с флагом три строки по LAYER_SHEET_ORDER с LayerWordmark 19 и подписями', () => {
    expect(SHEET).toMatch(/shopFeed = SHOP_FEED/);
    expect(SHEET).toMatch(/\{shopFeed \? \(/);
    expect(SHEET).toMatch(/LAYER_SHEET_ORDER\.map\(/);
    expect(SHEET).toMatch(/<LayerWordmark position=\{p\} size=\{LAYER_SIZE\.sheet\} \/>/);
    expect(SHEET).toMatch(/caption=\{LAYER_CAPTION\[p\]\}/);
    expect(SHEET).toMatch(/a11yLabel=\{layerWordmarkLabel\(p\)\}/);
    expect(SHEET).toMatch(/selected=\{position === p\}/);
  });

  it('без флага две строки как сегодня: «Общая лента» и KidsWordmark 19', () => {
    expect(SHEET).toMatch(/<Text style=\{styles\.rowTitle\}>Общая лента<\/Text>/);
    expect(SHEET).toMatch(/caption="Вещи для себя"/);
    expect(SHEET).toMatch(/caption="Детские вещи"/);
    expect(SHEET).toMatch(/<KidsWordmark size=\{19\} \/>/);
    expect(SHEET).toMatch(/selected=\{position !== 'kids'\}/);
    expect(SHEET).toMatch(/selected=\{position === 'kids'\}/);
  });
});

describe('избранное (FavoritesTray)', () => {
  it('с флагом «Shop» рядом с заголовком — ярлык LayerWordmark на 14, без флага прежняя подпись', () => {
    expect(TRAY).toMatch(/<LayerWordmark position="main" size=\{LAYER_SIZE\.section\} \/>/);
    expect(TRAY).toMatch(/<Text style=\{styles\.layerAcc\}>Shop<\/Text>/);
    expect(TRAY).toMatch(/layerAcc: \{ fontFamily: font\.semibold, fontSize: 13, color: color\.muted \}/);
  });
});
