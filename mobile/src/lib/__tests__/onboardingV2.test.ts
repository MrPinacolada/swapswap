/**
 * Онбординг v2 (D-0.29, D-0.30): набор слайдов по двум серверным признакам, копия без
 * запрещённых слов и тире, подпись главной кнопки, гейт навигатора.
 *
 * Рамка владельца здесь заперта буквально: существующим анонс первым, «Твой город» последним и
 * только без гео, набор 4 / 5 / 5 / 6 в этом порядке. Регрессия по копии молчит громче всего:
 * «сосед» и «рядом» уже вырезали из приложения дважды (memory: copy-no-neighbours-wording), и
 * новый экран — самое вероятное место, где они вернутся.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  ctaLabel,
  ONBOARDING_COPY,
  onboardingCopyStrings,
  onboardingSlides,
  shouldShowOnboarding,
  SIGNUP_BONUS_POINTS,
} from '../onboardingV2';
import type { OnboardingGateInput } from '../onboardingV2';

describe('набор слайдов', () => {
  it('новичок с гео: четыре — магазины, примерка, даром, баллы', () => {
    expect(onboardingSlides({ existing: false, needsCity: false })).toEqual([
      'swipe',
      'tryon',
      'free',
      'points',
    ]);
  });

  it('новичок без гео: пять, «Твой город» последним', () => {
    expect(onboardingSlides({ existing: false, needsCity: true })).toEqual([
      'swipe',
      'tryon',
      'free',
      'points',
      'city',
    ]);
  });

  it('существующий с гео: пять, анонс первым', () => {
    expect(onboardingSlides({ existing: true, needsCity: false })).toEqual([
      'announce',
      'swipe',
      'tryon',
      'free',
      'points',
    ]);
  });

  it('существующий без гео: все шесть', () => {
    expect(onboardingSlides({ existing: true, needsCity: true })).toEqual([
      'announce',
      'swipe',
      'tryon',
      'free',
      'points',
      'city',
    ]);
  });
});

describe('копия', () => {
  const strings = onboardingCopyStrings();

  it('есть и плоский список непустой', () => {
    expect(strings.length).toBeGreaterThan(20);
    for (const s of strings) expect(s.trim().length).toBeGreaterThan(0);
  });

  it('без «сосед», «рядом», «в твоём районе», «матч»', () => {
    for (const s of strings) expect(s).not.toMatch(/сосед|рядом|райо|матч/i);
  });

  it('без длинного и среднего тире', () => {
    for (const s of strings) expect(s).not.toMatch(/[—–]/);
  });

  it('заголовки и абзацы — дословно из макета', () => {
    expect(ONBOARDING_COPY.announce.title).toBe('Теперь в SWAP есть магазины');
    expect(ONBOARDING_COPY.announce.body).toBe(
      'Лента открывается на SWAP Shop: одежда из магазинов. Всё твоё на месте в SWAP Даром, там же кнопка «Отдать».',
    );
    expect(ONBOARDING_COPY.swipe.title).toBe('Свайпай одежду из магазинов');
    expect(ONBOARDING_COPY.tryon.body).toBe(
      'Сфотографируйся один раз. Дальше любая вещь примеряется на тебя, цену примерки видно заранее.',
    );
    expect(ONBOARDING_COPY.free.title).toBe('А ещё тут отдают бесплатно');
    expect(ONBOARDING_COPY.points.body).toBe(
      'Это не деньги. Баллы решают, кто заберёт вещь первым, когда хотят несколько человек.',
    );
    expect(ONBOARDING_COPY.city.body).toBe(
      'Последний шаг. Магазины и вещи там, где ты сможешь их забрать.',
    );
    expect(ONBOARDING_COPY.city.geo).toBe('Определить по геолокации');
  });

  it('критика §1: «+9» без минуса, стартовые 20, «Даром» и «Отдаю» как записки, не кнопки', () => {
    expect(ONBOARDING_COPY.points.big).toBe('+9');
    expect(ONBOARDING_COPY.points.giveChip).toBe('+9 баллов');
    expect(ONBOARDING_COPY.points.startChip).toBe('20 баллов');
    for (const s of strings) expect(s).not.toMatch(/^-\d|−\d/);
    expect(ONBOARDING_COPY.free.theirs.tag).toBe('Даром');
    expect(ONBOARDING_COPY.free.mine.chip).toBe('Отдаю');
  });

  it('никаких реальных брендов в подписях карточек: только «магазин»', () => {
    for (const card of Object.values(ONBOARDING_COPY.swipe.cards)) {
      expect(card.store).toBe('магазин');
    }
  });

  it('стартовый бонус совпадает с signup_bonus_points на бэке (число уже разъезжалось)', () => {
    const config = join(__dirname, '..', '..', '..', '..', 'backend', 'app', 'core', 'config.py');
    if (!existsSync(config)) return; // мобилка собирается и вне монорепо-чекаута
    const m = /signup_bonus_points:\s*int\s*=\s*(\d+)/.exec(readFileSync(config, 'utf8'));
    expect(m).not.toBeNull();
    expect(Number(m![1])).toBe(SIGNUP_BONUS_POINTS);
  });
});

describe('подпись главной кнопки', () => {
  // QA-10: на последнем слайде стояло «Начать» — D-0.29 требует «Далее» на КАЖДОМ, и «Начать»
  // на финише обещает новое действие, которого нет (кнопка та же, ведёт в ленту).
  it('«Далее» на каждом слайде, включая последний', () => {
    const four = onboardingSlides({ existing: false, needsCity: false });
    expect(ctaLabel(four, 0)).toBe('Далее');
    expect(ctaLabel(four, 2)).toBe('Далее');
    expect(ctaLabel(four, 3)).toBe('Далее');
    expect(onboardingCopyStrings()).not.toContain('Начать');
  });

  it('на слайде «Твой город» кнопки нет: завершает выбор', () => {
    const six = onboardingSlides({ existing: true, needsCity: true });
    expect(ctaLabel(six, 4)).toBe('Далее');
    expect(ctaLabel(six, 5)).toBeNull();
  });

  it('за пределами набора — ничего', () => {
    expect(ctaLabel(['swipe'], 3)).toBeNull();
  });
});

describe('гейт навигатора', () => {
  const base: OnboardingGateInput = {
    shopFeed: true,
    hydrated: true,
    seen: false,
    onboardingRequired: null,
    userId: 7,
    v2DoneUserId: null,
  };

  it('без флага — ровно прежнее правило: hydrated && !seen, сервер не смотрим', () => {
    expect(shouldShowOnboarding({ ...base, shopFeed: false })).toBe(true);
    expect(shouldShowOnboarding({ ...base, shopFeed: false, seen: true })).toBe(false);
    expect(shouldShowOnboarding({ ...base, shopFeed: false, hydrated: false })).toBe(false);
    // Сервер требует, а локально видели: без флага онбординга нет — как сегодня.
    expect(
      shouldShowOnboarding({ ...base, shopFeed: false, seen: true, onboardingRequired: true }),
    ).toBe(false);
    // Локально не видели, сервер не требует: без флага показываем прежний.
    expect(
      shouldShowOnboarding({ ...base, shopFeed: false, seen: false, onboardingRequired: false }),
    ).toBe(true);
  });

  it('с флагом решает сервер: существующий с seen=true всё равно увидит проход', () => {
    expect(shouldShowOnboarding({ ...base, seen: true, onboardingRequired: true })).toBe(true);
    expect(shouldShowOnboarding({ ...base, seen: false, onboardingRequired: false })).toBe(false);
  });

  it('локальная отметка этого аккаунта бьёт отставший сервер; чужая — нет', () => {
    expect(
      shouldShowOnboarding({ ...base, onboardingRequired: true, v2DoneUserId: 7 }),
    ).toBe(false);
    expect(
      shouldShowOnboarding({ ...base, onboardingRequired: true, v2DoneUserId: 3 }),
    ).toBe(true);
  });

  it('сервер не ответил (офлайн, старый бэк) — страховка по локальному seen', () => {
    expect(shouldShowOnboarding({ ...base, onboardingRequired: null, seen: false })).toBe(true);
    expect(shouldShowOnboarding({ ...base, onboardingRequired: null, seen: true })).toBe(false);
  });

  it('до гидрации диска ничего не показываем', () => {
    expect(shouldShowOnboarding({ ...base, hydrated: false, onboardingRequired: true })).toBe(
      false,
    );
  });
});
