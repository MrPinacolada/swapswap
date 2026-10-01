/**
 * Замки по трём багам перед OTA (owner 26.09, Android). Поведение анимаций и клавиатуры jest не
 * гоняет — заперта проводка по исходнику, как в соседних тестах.
 *
 * 1. Шторки с полем ввода не ставят `android_keyboardInputMode="adjustResize"`: gorhom в этом
 *    режиме не поднимает шторку сам, а при edge-to-edge (Expo SDK 54) окно не ужимается —
 *    клавиатура ложилась поверх поля промокода.
 * 2. Чат после отправки текста или фото прокручивается к новому сообщению.
 * 3. Выброс карточки доводит задний «вдох» до позы верхней (масштаб 1, без сдвига), и при
 *    передаче нечему доскакивать рывком.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';

const SRC = join(__dirname, '..', '..', '..');

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (name === '__tests__' || name === 'node_modules') continue;
    if (statSync(p).isDirectory()) out.push(...sources(p));
    else if (p.endsWith('.tsx') || p.endsWith('.ts')) out.push(p);
  }
  return out;
}

describe('клавиатура в шторках на Android', () => {
  it('ни одна шторка не просит adjustResize', () => {
    const bad = sources(SRC).filter((p) =>
      /android_keyboardInputMode="adjustResize"/.test(readFileSync(p, 'utf8')),
    );
    expect(bad).toEqual([]);
  });
});

describe('чат сделки', () => {
  const CHAT = readFileSync(join(SRC, 'screens', 'deal', 'DealChatScreen.tsx'), 'utf8');

  it('после отправки текста и фото список едет к новому сообщению', () => {
    expect(CHAT).toMatch(/listRef\.current\?\.scrollToOffset\(\{ offset: 0, animated: true \}\)/);
    const send = CHAT.slice(CHAT.indexOf('const onSend = useCallback('));
    expect(send.slice(0, send.indexOf('.catch('))).toMatch(/scrollToNewest\(\);/);
    const photos = CHAT.slice(CHAT.indexOf('const onPickPhotos = useCallback('));
    expect(photos.slice(0, photos.indexOf('.catch('))).toMatch(/scrollToNewest\(\);/);
    expect(CHAT).toMatch(/<FlatList\s+ref=\{listRef\}/);
  });
});

describe('передача карточки после свайпа', () => {
  const DECK = readFileSync(join(SRC, 'components', 'feed', 'SwipeDeck.tsx'), 'utf8');

  it('выброс ведёт прогресс за порог до HANDOFF — и кнопкой, и жестом', () => {
    expect(DECK).toMatch(/^const HANDOFF = 1\.\d+;$/m);
    // Кнопка и жест у вещи и столько же у нуджа бота: с 2026-10-01 он запись колоды (T-11) и
    // уходит той же передачей.
    expect(DECK.match(/dragProgress\.value = withTiming\(HANDOFF,/g)).toHaveLength(4);
    expect(DECK).not.toMatch(/dragProgress\.value = withTiming\(1,/);
  });

  it('передача: следующая закреплена в позе верхней, прогресс обнуляется сразу', () => {
    const swiped = DECK.slice(DECK.indexOf('const onSwiped = useCallback('));
    const body = swiped.slice(0, swiped.indexOf('setCursor('));
    // Наверх может подниматься и нудж бота, лежавший за вещью (`PROMO_ID`, T-11).
    const pin = body.indexOf('promoted.value = promoUp ? PROMO_ID : (items[cursor + 1]?.id ?? -1);');
    const reset = body.indexOf('dragProgress.value = 0;');
    expect(pin).toBeGreaterThan(-1);
    expect(reset).toBeGreaterThan(pin); // сначала закрепить, потом обнулить
    expect(DECK).toMatch(/const p = promoted\.value === itemId \? HANDOFF : dragProgress\.value;/);
    // Отложенный (анимированный) сброс оставлял новую заднюю в позе верхней — её было видно.
    expect(DECK).not.toMatch(/useLayoutEffect/);
  });

  it('поза задней карточки — прямо от прогресса, без пружин; верхняя в масштабе 1', () => {
    // Два стиля карточки — у вещи и у нуджа бота (T-11); оба на общей `backPose`.
    const styles = DECK.split('const cardStyle = useAnimatedStyle(')
      .slice(1)
      .map((b) => b.slice(0, b.indexOf('}, [active, width')));
    expect(styles).toHaveLength(2);
    for (const style of styles) {
      expect(style).not.toMatch(/withSpring|withTiming/);
      expect(style).toMatch(/\{ scale: 1 \}/);
      expect(style).toMatch(/transform: backPose\(p\)/);
    }
    const poseStart = DECK.indexOf('function backPose(');
    const pose = DECK.slice(poseStart, DECK.indexOf('\n}\n', poseStart));
    expect(pose).not.toMatch(/withSpring|withTiming/);
  });

  it('задняя карточка на HANDOFF в позе верхней: масштаб 1, сдвиг 0', () => {
    expect(DECK).toMatch(/\[0, 1, HANDOFF\], \[0\.96, 0\.99, 1\]/);
    expect(DECK).toMatch(/\[0, 1, HANDOFF\], \[8, 2, 0\]/);
    expect(DECK.match(/easing: FLING_EASING,/g)).toHaveLength(4); // вещь и нудж, кнопка и жест
  });
});
