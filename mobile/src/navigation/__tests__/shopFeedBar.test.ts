/**
 * Бар вариант Б (D-0.18) в классическом навигаторе. Поведение «при main четыре слота и нет
 * диска, при free пять и диск» — чистая функция `barLayout` (lib/shopFeed). Этот jest компонентов
 * не рендерит, поэтому то, КАК навигатор её применяет, заперто ассертами по исходнику (приём из
 * `components/feed/__tests__/feedCard.test.ts`): триггер — стор позиции, а не фокус таба; без
 * флага ни одна ветка бар не трогает; длительность и кривая из темы; reduce-motion мгновенно.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { barLayout, barSlotCount, FEED_POSITIONS, SHOP_FEED } from '../../lib/shopFeed';

const NAV = readFileSync(join(__dirname, '..', 'TabNavigatorClassic.tsx'), 'utf8');
const FLAG = readFileSync(join(__dirname, '..', '..', 'lib', 'shopFeed.ts'), 'utf8');

/** Слотов в баре с гардеробом (пять), как в `SLOT_COUNT` навигатора. */
const BASE = 5;

describe('раскладка бара', () => {
  it('при main четыре слота и нет диска', () => {
    const layout = barLayout('main', true);
    expect(barSlotCount(BASE, layout)).toBe(4);
    expect(layout.disc).toBe(false);
  });

  it('при kids тоже четыре и без диска', () => {
    const layout = barLayout('kids', true);
    expect(barSlotCount(BASE, layout)).toBe(4);
    expect(layout.disc).toBe(false);
  });

  it('на табе гардероба диск есть при любой ленте, но слот не возвращается (владелец 22.09)', () => {
    // Без диска вещь в шкаф добавить неоткуда: там он второе лицо, «в шкаф», а не «Отдать».
    for (const p of FEED_POSITIONS) {
      const layout = barLayout(p, true, { wardrobeTab: true });
      expect(layout.disc).toBe(true);
      // Слот «Отдать» на магазинных лентах остаётся схлопнутым: подпись врала бы, а бар прыгал
      // бы ширинами при переключении таба.
      expect(barSlotCount(BASE, layout)).toBe(p === 'free' ? 5 : 4);
    }
  });

  it('при free пять слотов и диск', () => {
    const layout = barLayout('free', true);
    expect(barSlotCount(BASE, layout)).toBe(5);
    expect(layout.disc).toBe(true);
  });

  it('без флага пять и диск при любой позиции — бар как сегодня', () => {
    for (const p of FEED_POSITIONS) {
      expect(barLayout(p, false)).toEqual({ giveSlot: true, disc: true });
    }
    // Дефолтный параметр функции — сама константа: с 28.09 она поднята, и живой навигатор на
    // Shop получает раскладку без диска.
    expect(SHOP_FEED).toBe(true);
    expect(barLayout('main')).toEqual({ giveSlot: false, disc: false });
  });

  it('слот и диск ходят парой: нет случая «слот есть, диска нет» или наоборот', () => {
    for (const p of FEED_POSITIONS) {
      for (const flag of [false, true]) {
        const l = barLayout(p, flag);
        expect(l.giveSlot).toBe(l.disc);
      }
    }
  });
});

describe('навигатор применяет раскладку', () => {
  it('флаг — константа в lib/shopFeed, поднята 28.09', () => {
    expect(FLAG).toMatch(/^const SHOP_FEED_RELEASE = true;$/m);
  });

  it('триггер — позиция ленты из стора плюс таб гардероба (владелец 22.09)', () => {
    expect(NAV).toMatch(/const feedPosition = useFeedMode\(\(s\) => s\.feedPosition\)/);
    // Позиция ленты решает раскладку строки; таб гардероба — ТОЛЬКО видимость диска, там он
    // «добавить вещь в шкаф». `onFeed` и `giveFocused` в раскладке по-прежнему не участвуют.
    // REL: раскладку решает ЖИВОЙ Shop (клиентский флаг и сервер), а не голая константа: при
    // выключенном на сервере Shop диск «Отдать» обязан остаться на месте.
    expect(NAV).toMatch(/const shopLive = useShopLive\(\)/);
    expect(NAV).toMatch(
      /const bar = barLayout\(feedPosition, shopLive, \{ wardrobeTab: onWardrobe \}\)/,
    );
    expect(NAV).not.toMatch(/barLayout\([^)]*(onFeed|giveFocused)/);
  });

  it('без флага опции «Отдать» и док диска не меняются: все новые ветки за SHOP_FEED', () => {
    expect(NAV).toMatch(/\.\.\.\(SHOP_FEED \? \{ tabBarItemStyle: styles\.giveItem, tabBarButton: renderGiveSlot \} : null\)/);
    expect(NAV).toMatch(/opacity: SHOP_FEED \? Animated\.multiply\(notchOpacity, reveal\) : notchOpacity/);
    expect(NAV).toMatch(/transform: SHOP_FEED\s*\?\s*\[/);
    expect(NAV).toMatch(/\.\.\.\(SHOP_FEED \? \{ opacity: reveal \} : null\)/);
    expect(NAV).toMatch(/pointerEvents=\{SHOP_FEED && !bar\.disc \? 'none' : 'box-none'\}/);
  });

  it('появление диска не играет оборот лица: лицо ставится мгновенно (владелец 22.09)', () => {
    // Иначе при входе в гардероб с магазинной ленты играли две анимации разом — проявление и
    // оборот, — и было видно, как кнопка добавления превращается в «Отдать» и обратно.
    expect(NAV).toMatch(/const discShownRef = useRef\(bar\.disc\);/);
    // Уход: лицо не трогаем вовсе, диск гаснет тем, каким был (иначе виден зелёный плюс).
    expect(NAV).toMatch(/if \(!bar\.disc\) \{[\s\S]{0,400}?discShownRef\.current = false;/);
    // Появление: лицо и посадка ставятся молча, видимость ведёт `reveal`.
    expect(NAV).toMatch(/if \(!discShownRef\.current\) \{[\s\S]{0,400}?flip\.setValue\(face\);\s*tuck\.setValue\(floating \? 0 : 1\);/);
    // Хореография оборота остаётся для перехода между видимыми состояниями (Даром → Гардероб).
    expect(NAV).toMatch(/if \(faceRef\.current !== face\) \{/);
  });

  it('диск проявляется с масштабом 0,6→1, выемка гаснет вместе с ним', () => {
    expect(NAV).toMatch(/outputRange: \[0\.6, 1\]/);
    expect(NAV).toMatch(/Animated\.multiply\(notchOpacity, reveal\)/);
  });

  it('320 мс на кривой easeOut из темы, reduce-motion — мгновенно', () => {
    // Слот (reanimated) и диск (RN Animated) едут одной длительностью и одной кривой.
    expect(NAV).toMatch(/giveSlotWidth\.value = withTiming\(giveSlotTarget, \{\s*duration: dur\.d2,\s*easing: RE_EASE,\s*reduceMotion: ReduceMotion\.System,/);
    expect(NAV).toMatch(/const RE_EASE = ReEasing\.bezier\(easeOut\[0\], easeOut\[1\], easeOut\[2\], easeOut\[3\]\)/);
    expect(NAV).toMatch(/toValue: bar\.disc \? 1 : 0,\s*duration: reduceMotion \? 0 : dur\.d2,/);
  });

  it('ширина слота: одна пятая строки бара или ноль', () => {
    expect(NAV).toMatch(/const giveSlotTarget = bar\.giveSlot \? barInner \/ SLOT_COUNT : 0/);
    expect(NAV).toMatch(/giveItem: \{ flex: 0 \}/);
    expect(NAV).toMatch(/giveSlot: \{ flex: 1, overflow: 'hidden' \}/);
  });

  it('спрятанные слот и диск выключены для пальца и диктора', () => {
    expect(NAV).toMatch(/pointerEvents=\{open \? 'auto' : 'none'\}/);
    expect(NAV).toMatch(/accessibilityElementsHidden=\{!open\}/);
    expect(NAV).toMatch(/accessibilityElementsHidden: !bar\.disc/);
  });

  it('D-92 снят по D-0.2 — записано в коде, а не только в решениях', () => {
    expect(NAV).toMatch(/D-92[^\n]*D-0\.2/);
  });
});
