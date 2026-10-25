/**
 * Аналитика v2, волна 2: замки по ИСХОДНИКУ (компонентов этот jest не рендерит, приём
 * `shopWardrobeSurface.test.ts`). Что заперто:
 *   - `client:shop_card_tap` новый бандл не шлёт нигде: его место занял `client:product_open`, и
 *     два события на одно открытие задвоили бы воронку Shop;
 *   - каждый переход на экран товара несёт `source`, и у известных путей он свой; сам экран
 *     шлёт `client:product_open` один раз на маршрут и товар;
 *   - выбор фото, результат примерки образа и свайпы ленты магазинов шлются там, где должны.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const SRC = join(__dirname, '..', '..');
const read = (rel: string): string => readFileSync(join(SRC, rel), 'utf8');

/** Без комментариев: в них живут те же слова, и совпадение по ним ничего не доказывает. */
const stripComments = (s: string): string =>
  s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[^:])\/\/.*$/gm, '$1');

/** Все исходники приложения, кроме тестов. */
function sources(dir: string = SRC): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) {
      return name === '__tests__' || name.startsWith('.') ? [] : sources(path);
    }
    return /\.tsx?$/.test(name) ? [relative(SRC, path)] : [];
  });
}

const ALL = sources().map((rel) => ({ rel, code: stripComments(read(rel)) }));

/** Второй аргумент перехода на `ShopProduct` — объект параметров со сбалансированными скобками. */
function productNavParams(code: string): string[] {
  const out: string[] = [];
  const re = /(?:navigate|push|replace)\(\s*'ShopProduct'\s*,\s*\{/g;
  for (let m = re.exec(code); m != null; m = re.exec(code)) {
    let depth = 0;
    const start = m.index + m[0].length - 1;
    for (let i = start; i < code.length; i += 1) {
      if (code[i] === '{') depth += 1;
      else if (code[i] === '}') {
        depth -= 1;
        if (depth === 0) {
          out.push(code.slice(start, i + 1));
          break;
        }
      }
    }
  }
  return out;
}

/** Переход на `ShopProduct` без объекта параметров (одно имя роута). */
const BARE_NAV = /(?:navigate|push|replace)\(\s*'ShopProduct'\s*\)/;

describe('client:product_open вместо client:shop_card_tap', () => {
  it('shop_card_tap не шлёт ни один исходник', () => {
    const hits = ALL.filter((f) => /['"]client:shop_card_tap['"]/.test(f.code)).map((f) => f.rel);
    expect(hits).toEqual([]);
  });

  it('product_open шлёт только экран товара', () => {
    const hits = ALL.filter((f) => /['"]client:product_open['"]/.test(f.code)).map((f) => f.rel);
    expect(hits).toEqual([join('screens', 'shop2', 'ShopProduct2Screen.tsx')]);
  });

  it('экран шлёт событие один раз на маршрут и товар', () => {
    const screen = stripComments(read('screens/shop2/ShopProduct2Screen.tsx'));
    expect(screen).toMatch(/const productOpens = new OnceLatch\(\);/);
    expect(screen).toMatch(
      /if \(productOpens\.take\(openKey\(route\.key, id\)\)\) track\('client:product_open', productOpenProps\(source\)\);/,
    );
  });
});

describe('каждый переход на экран товара несёт source', () => {
  const navs = ALL.flatMap((f) => productNavParams(f.code).map((params) => ({ rel: f.rel, params })));

  it('переходы найдены, и без параметров нет ни одного', () => {
    expect(navs.length).toBeGreaterThanOrEqual(7);
    expect(ALL.filter((f) => BARE_NAV.test(f.code)).map((f) => f.rel)).toEqual([]);
  });

  it('у каждого перехода есть source', () => {
    const missing = navs.filter((n) => !/\bsource\b/.test(n.params)).map((n) => n.rel);
    expect(missing).toEqual([]);
  });

  it('у известных путей источник свой', () => {
    const sourceOf = (rel: string): string[] =>
      navs
        .filter((n) => n.rel === rel)
        .map((n) => /source(?::\s*'([a-z]+)')?/.exec(n.params)?.[1] ?? '<переменная>');
    expect(sourceOf(join('screens', 'shop', 'ShopLookScreen.tsx'))).toEqual(['look', 'look']);
    expect(sourceOf(join('screens', 'stylist', 'StylistLookScreen.tsx'))).toEqual(['stylist']);
    expect(sourceOf(join('screens', 'style', 'MoodResultScreen.tsx'))).toEqual(['mood']);
    expect(sourceOf(join('lib', 'pushRuntime.ts'))).toEqual(['push']);
  });

  it('параметр source в типе роута обязателен: тайпчек не пропустит переход без него', () => {
    const types = stripComments(read('navigation/types.ts'));
    expect(types).toMatch(/ShopProduct: \{[^}]*\bsource: ProductOpenSource;[^}]*\}/);
  });
});

describe('воронка примерки', () => {
  it('примерка образа: новое фото — gallery, повтор с тем же кадром — saved', () => {
    const look = stripComments(read('components/wardrobe/LookTryOnSheet.tsx'));
    expect(look).toMatch(
      /if \(res\.canceled \|\| !res\.assets\[0\]\) return;\s*track\('client:tryon_photo_picked', tryOnPhotoPickedProps\('gallery', 'look'\)\);/,
    );
    expect(look).toMatch(
      /if \(body != null\) \{\s*track\('client:tryon_photo_picked', tryOnPhotoPickedProps\('saved', 'look'\)\);\s*await startRun\(body\);/,
    );
  });

  it('результат образа отмечается один раз на запуск цепочки', () => {
    const look = stripComments(read('components/wardrobe/LookTryOnSheet.tsx'));
    expect(look).toMatch(/runSeq\.current \+= 1;/);
    expect(look).toMatch(
      /if \(viewedRun\.current !== runSeq\.current\) \{\s*viewedRun\.current = runSeq\.current;\s*track\(\s*'client:look_tryon_result_viewed',\s*lookTryOnResultProps\(/,
    );
    // Только на финальном ивенте с результатом, не на `failed`.
    const at = look.indexOf("'client:look_tryon_result_viewed'");
    const done = look.lastIndexOf("msg.type === 'look:tryon_partial'", at);
    const failed = look.indexOf("msg.type === 'look:tryon_failed'");
    expect(done).toBeGreaterThan(-1);
    expect(at).toBeGreaterThan(done);
    expect(failed).toBeGreaterThan(at);
  });
});

describe('свайпы ленты магазинов', () => {
  it('каждый свайп колоды считается в счётчик захода', () => {
    const shop = stripComments(read('screens/shop2/ShopFeed2Screen.tsx'));
    expect(shop).toMatch(/countShopSwipe\('shop'\);/);
  });
});
