/**
 * H7 (план ленты 25.09, D-0.11): с живым Shop бесплатное детское от людей — чип «Детское» в
 * ленте Даром, а не позиция. Позиция `kids` ведёт в магазинную SWAP Kids, и без чипа детские
 * вещи от людей пропадали из свайп-ленты совсем. Jest компонентов не рендерит — замки по
 * исходнику (приём `shopFeedLock.test`).
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { DECK_PREFETCH_AT } from '../../../lib/deckTail';

const read = (rel: string): string => readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
const FEED = read('screens/feed/FeedScreen.tsx');
const SHEET = read('components/feed/FeedFilterSheet.tsx');
const DECK = read('components/shop/ShopSwipeDeck.tsx');

const stripComments = (src: string): string =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '')
    .replace(/\s\/\/[^\n]*$/gm, '');

describe('чип «Детское» в Даром', () => {
  it('детская лента Даром = groups=KIDS в загрузке, догрузке и замене по курсору решения', () => {
    expect([...FEED.matchAll(/group: kidsFeed \? 'KIDS' : null/g)]).toHaveLength(3);
    expect(FEED).toMatch(/const kidsFeed = shopLive \? kidsChip : kids;/);
  });

  it('применение чипа не трогает позицию ленты', () => {
    const apply = /const applyFilter = useCallback\(([\s\S]*?)\n  \);/.exec(FEED)?.[1] ?? '';
    // Без Shop чип по-прежнему режим (`setKids`); вокруг него только замер смены ленты (v2).
    expect(apply).toMatch(
      /if \(shopLive\) setKidsChip\(kidsNext\);\s*else \{[^}]*?setKids\(kidsNext\);[\s\S]*?'chip'\)/,
    );
    expect(apply).not.toMatch(/setFeedPosition/);
  });

  it('чип — фильтр: точка на иконке шторки, сброс снимает и его', () => {
    expect(FEED).toMatch(/const filtered = otherFiltered \|\| \(shopLive && kidsChip\);/);
    expect(FEED).toMatch(/const clearFilter = useCallback\(\(\) => \{\s*setItems\(null\);\s*setKidsChip\(false\);/);
  });

  it('шторка подписывает пару «Вся лента» / «Детское» только с живым Shop', () => {
    expect(FEED).toMatch(/kidsChip=\{shopLive\}/);
    expect(SHEET).toMatch(/label=\{kidsChip \? 'Детское' : 'SWAP Kids · детское'\}/);
  });

  it('у чипа свой пустой экран с выходом ко всей ленте, без фона Kids', () => {
    expect(FEED).toMatch(/shopLive && kidsChip \? \(/);
    expect(FEED).toMatch(/title="Детских вещей пока нет"/);
    expect(FEED).toMatch(/cta="Показать всю ленту"/);
    // D-169: фон ещё гаснет на время ухода на другой экран и может начать с прошлой непрозрачности.
    expect(FEED).toMatch(/<KidsBackdrop active=\{kids && !shopLive && !leaving\} from=\{backdropFrom\} \/>/);
  });

  it('новые строки без «сосед», «рядом», «в твоём районе», «матч» и длинного тире', () => {
    const fresh = [
      'Детских вещей пока нет',
      'Новые появляются каждый день. Загляни позже или вернись ко всей ленте.',
      'Показать всю ленту',
      'Детское',
      'Нет связи. Отправим, как только она появится.',
      'Слишком быстро. Секунду и продолжай.',
    ];
    const code = stripComments(FEED) + stripComments(SHEET);
    for (const line of fresh) {
      expect(code).toContain(line);
      expect(line).not.toMatch(/сосед|\bрядом\b|в твоём районе|\bматч|—/i);
    }
  });
});

describe('PREFETCH_AT колоды Shop', () => {
  // Порог переехал в общий `lib/deckTail` (волна C: тот же у Даром); эффект — в deckTail.test.ts.
  it('догрузка при трёх оставшихся карточках', () => {
    expect(DECK).toContain('deckNeedsMore(products.length, cursor)');
    expect(DECK_PREFETCH_AT).toBe(3);
  });
});
