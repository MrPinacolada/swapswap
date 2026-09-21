/**
 * Экран онбординга v2 (D-0.29, D-0.30). Этот jest компонентов не рендерит, поэтому рамка
 * владельца заперта ассертами по исходнику (приём `navigation/__tests__/shopFeedBar.test.ts`):
 * нет «Пропустить», крестик только у слайда «Твой город» и он завершает; копия только из
 * `ONBOARDING_COPY`; гео тем же потоком, что лента; завершение = локальная отметка + позиция
 * `main` + PUT + приземление в ленту; reduce-motion уважается; на сливе светлая кнопка и
 * белые точки; страницы скроллятся по вертикали.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { ONBOARDING_COPY } from '../../../lib/onboardingV2';

const SRC = readFileSync(join(__dirname, '..', 'OnboardingV2Screen.tsx'), 'utf8');
const OLD = readFileSync(join(__dirname, '..', 'OnboardingScreen.tsx'), 'utf8');

describe('рамка владельца', () => {
  it('кнопки «Пропустить» нет; у прежнего экрана она есть (замок, что это не тот же файл)', () => {
    expect(SRC).not.toMatch(/>\s*Пропустить\s*</);
    expect(SRC).not.toMatch(/skip/i);
    expect(OLD).toMatch(/>\s*Пропустить\s*</);
  });

  it('крестик один — на слайде «Твой город», и он завершает онбординг', () => {
    const closes = SRC.match(/accessibilityLabel=\{c\.close\}/g) ?? [];
    expect(closes).toHaveLength(1);
    expect(SRC).toMatch(/onPress=\{onDone\}\s*hitSlop=\{8\}\s*accessibilityRole="button"\s*accessibilityLabel=\{c\.close\}/);
    // Крестик живёт внутри CitySlide, у остальных слайдов такого элемента нет.
    const cityStart = SRC.indexOf('function CitySlide');
    expect(SRC.indexOf('accessibilityLabel={c.close}')).toBeGreaterThan(cityStart);
  });

  it('аппаратная стрелка Android листает назад, с первого слайда отдаётся системе', () => {
    expect(SRC).toMatch(/BackHandler\.addEventListener\('hardwareBackPress', \(\) => \{\s*if \(page === 0\) return false;\s*goTo\(page - 1\);\s*return true;/);
  });

  it('пейджер со свайпом: горизонтальный ScrollView с paging, страницы скроллятся по вертикали', () => {
    expect(SRC).toMatch(/<Animated\.ScrollView[\s\S]*?horizontal\s+pagingEnabled/);
    // Каждый слайд — свой вертикальный ScrollView (контент не наезжает на точки).
    expect((SRC.match(/<ScrollView\s+contentContainerStyle=/g) ?? []).length).toBeGreaterThanOrEqual(3);
  });

  it('набор слайдов фиксируется на монтировании из профиля', () => {
    expect(SRC).toMatch(/useState<OnboardingSlideKey\[\]>\(\(\) => \{\s*const p = useProfile\.getState\(\);\s*return onboardingSlides\(\{ existing: p\.onboardingExisting, needsCity: p\.onboardingNeedsCity \}\)/);
  });
});

describe('завершение', () => {
  it('идемпотентно: локальная отметка по id, позиция main + PUT, приземление в ленту', () => {
    expect(SRC).toMatch(/if \(finished\.current\) return;\s*finished\.current = true;/);
    expect(SRC).toMatch(/useOnboarding\.getState\(\)\.completeV2\(useProfile\.getState\(\)\.userId\)/);
    expect(SRC).toMatch(/feed\.setFeedPosition\('main'\)/);
    // PUT сам — только когда стор уже стоял на main и порт записи не сработал бы.
    expect(SRC).toMatch(/if \(alreadyMain\) void putFeedPosition\('main'\)\.catch\(\(\) => undefined\)/);
    expect(SRC).toMatch(/navigation\.replace\('Tabs', \{ screen: 'Feed' \}\)/);
  });

  it('«Начать» на последнем слайде без города зовёт finish, иначе следующий слайд', () => {
    expect(SRC).toMatch(/if \(page >= slides\.length - 1\) finish\(\);\s*else goTo\(page \+ 1\);/);
  });
});

describe('слайд «Твой город»', () => {
  it('гео тем же потоком, что лента: разрешение → точка → updateLocation; отказ оставляет на слайде', () => {
    expect(SRC).toMatch(/Location\.requestForegroundPermissionsAsync\(\)/);
    expect(SRC).toMatch(/if \(status !== 'granted'\) return;/);
    expect(SRC).toMatch(/Location\.getCurrentPositionAsync\(\{ accuracy: Location\.Accuracy\.Balanced \}\)/);
    expect(SRC).toMatch(/updateLocation\(pos\.coords\.latitude, pos\.coords\.longitude\)/);
    // Город не разрешился по точке — остаёмся со списком, а не завершаем вслепую.
    expect(SRC).toMatch(/if \(user\.district\) \{\s*useProfile\.getState\(\)\.applyUser\(user\);\s*onDone\(\);/);
  });

  it('список из getCities, выбор — updateDistrict (тот же PATCH, что у GeoPicker) → завершение', () => {
    expect(SRC).toMatch(/getCities\(\)/);
    expect(SRC).toMatch(/const user = await updateDistrict\(city\);\s*useProfile\.getState\(\)\.applyUser\(user\);\s*onDone\(\);/);
    // Ошибка сохранения — тост, человек остаётся на слайде.
    expect(SRC).toMatch(/showToast\(offline \? c\.saveOffline : c\.saveFailed\)/);
  });

  it('на этом слайде главной кнопки в доке нет — её место занимает «Определить по геолокации»', () => {
    expect(SRC).toMatch(/\{cta != null \? <Cta label=\{cta\} onPress=\{next\} pager=\{pager\} \/> : null\}/);
    expect(SRC).toMatch(/name="location-outline"/);
  });
});

describe('визуал по макету', () => {
  it('копия только из ONBOARDING_COPY: абзацы в исходнике экрана не захардкожены', () => {
    for (const key of ['announce', 'swipe', 'tryon', 'free', 'points', 'city'] as const) {
      expect(SRC).not.toContain(ONBOARDING_COPY[key].body);
      // Заголовок не стоит текстовым узлом JSX (в комментариях упоминаться может).
      expect(SRC).not.toContain(`>${ONBOARDING_COPY[key].title}<`);
    }
    expect(SRC).toMatch(/title=\{COPY\.swipe\.title\} body=\{COPY\.swipe\.body\}/);
    expect(SRC).not.toMatch(/сосед|рядом|райо|матч/i);
  });

  it('заголовок Unbounded 26/30, абзац Golos 15/21 muted, кнопка 56 радиус 13', () => {
    expect(SRC).toMatch(/title: \{\s*fontFamily: font\.display,\s*fontSize: 26,\s*lineHeight: 30,/);
    expect(SRC).toMatch(/body: \{\s*fontFamily: font\.regular,\s*fontSize: 15,\s*lineHeight: 21,\s*color: color\.muted,/);
    expect(SRC).toMatch(/cta: \{ height: 56, borderRadius: radius\.btn,/);
    expect(SRC).toMatch(/geo: \{\s*marginTop: 24,\s*height: 56,\s*borderRadius: radius\.btn,\s*backgroundColor: color\.btnBg,/);
  });

  it('точки: чернила 25 % / primaryDeep, на сливе белый 50 % / onDeep, активная 18×6', () => {
    expect(SRC).toMatch(/const INK_25 = 'rgba\(39,33,40,0\.25\)'/);
    expect(SRC).toMatch(/const WHITE_50 = 'rgba\(255,255,255,0\.5\)'/);
    expect(SRC).toMatch(/width: 6 \+ 12 \* active/);
    expect(SRC).toMatch(/interpolateColor\(plum, \[0, 1\], \[color\.primaryDeep, color\.onDeep\]\)/);
  });

  it('слива: фон корня, светлая кнопка с текстом сливой, светлый статус-бар', () => {
    expect(SRC).toMatch(/\[color\.bg, color\.primaryDeep\]/);
    expect(SRC).toMatch(/\[color\.btnBg, color\.onDeep\]/);
    expect(SRC).toMatch(/\[color\.white, color\.primaryDeep\]/);
    expect(SRC).toMatch(/<StatusBar style=\{plumNow \? 'light' : 'dark'\} \/>/);
  });

  it('«+9» Unbounded 72 primaryDeep; чипы give-tint и sunk; «Даром» розой, «Отдаю» зелёным', () => {
    expect(SRC).toMatch(/bigNum: \{\s*fontFamily: font\.display,\s*fontSize: 72,\s*lineHeight: 76,\s*letterSpacing: -3,\s*color: color\.primaryDeep,/);
    expect(SRC).toMatch(/amtPlus: \{ backgroundColor: color\.giveTint \}/);
    expect(SRC).toMatch(/amtNeutral: \{ backgroundColor: color\.surfaceSunk \}/);
    expect(SRC).toMatch(/polFree: \{ fontFamily: font\.bold, color: color\.accentDeep \}/);
    expect(SRC).toMatch(/giveChipText: \{ fontFamily: font\.bold, fontSize: 11, lineHeight: 14, color: color\.giveDeep \}/);
  });

  it('пилюля «Try on» — существующий TryOnBadge, сердце розой accent', () => {
    expect(SRC).toMatch(/import \{ TryOnBadge \} from '\.\.\/\.\.\/components\/feed\/TryOnBadge'/);
    expect(SRC).toMatch(/<TryOnBadge \/>/);
    expect(SRC).toMatch(/backgroundColor: color\.accent,/);
  });

  it('reduce-motion: переход между слайдами без анимации', () => {
    expect(SRC).toMatch(/const reduced = useReducedMotion\(\)/);
    expect(SRC).toMatch(/animated: !reduced/);
  });

  it('картинки — из ассетов приложения, без внешних ссылок', () => {
    expect(SRC).toMatch(/require\('\.\.\/\.\.\/assets\/onboarding\/ob-coat\.webp'\)/);
    expect(SRC).not.toMatch(/https?:\/\//);
  });
});
