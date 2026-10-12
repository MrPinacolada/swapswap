/**
 * Аналитика v2, волна 1: смена ленты и конец колоды. Ошибка здесь не видна ни на одном экране:
 * она проявляется рядом в отчёте — переход, посчитанный дважды или не там, и «лента кончилась»
 * у человека, у которого просто медленная сеть.
 */
import { deckEndEdge, feedName, feedSwitchProps } from '../feedEvents';

describe('feedName', () => {
  it('позиции ленты → имена в событиях: main — это Shop', () => {
    expect(feedName('main')).toBe('shop');
    expect(feedName('kids')).toBe('kids');
    expect(feedName('free')).toBe('free');
  });
});

describe('feedSwitchProps', () => {
  it('реальная смена — from/to именами лент и источник как есть', () => {
    expect(feedSwitchProps('main', 'free', 'header')).toEqual({
      from: 'shop',
      to: 'free',
      via: 'header',
    });
    expect(feedSwitchProps('free', 'kids', 'sheet')).toEqual({
      from: 'free',
      to: 'kids',
      via: 'sheet',
    });
    expect(feedSwitchProps('free', 'kids', 'chip')).toEqual({ from: 'free', to: 'kids', via: 'chip' });
    expect(feedSwitchProps('kids', 'free', 'cta')).toEqual({ from: 'kids', to: 'free', via: 'cta' });
  });

  it('позиция не сменилась — события нет (шторка фильтров шлёт `setKids(false)` на каждом применении)', () => {
    expect(feedSwitchProps('free', 'free', 'chip')).toBeNull();
    expect(feedSwitchProps('main', 'main', 'sheet')).toBeNull();
  });
});

describe('deckEndEdge', () => {
  /** Прогон последовательности кадров деки, как её видит эффект: сколько раз ушло событие. */
  function run(frames: { hasCard: boolean; atEnd: boolean }[]): number {
    let sent = false;
    let count = 0;
    for (const f of frames) {
      const edge = deckEndEdge(sent, f);
      sent = edge.sent;
      if (edge.send) count += 1;
    }
    return count;
  }

  const card = { hasCard: true, atEnd: false };
  const loading = { hasCard: false, atEnd: false }; // скелетон: страница в пути
  const failed = { hasCard: false, atEnd: false }; // «Повторить»: догрузка упала
  const end = { hasCard: false, atEnd: true };

  it('один раз на опустошение, сколько бы ни было ре-рендеров конца', () => {
    expect(run([card, card, end, end, end])).toBe(1);
  });

  it('пустая дека в ожидании страницы и упавшая догрузка — не конец', () => {
    expect(run([card, loading, loading])).toBe(0);
    expect(run([card, failed])).toBe(0);
  });

  it('догрузка пришла — карточки вернулись — следующее опустошение снова считается', () => {
    expect(run([card, end, card, card, end])).toBe(2);
  });

  it('конец → скелетон фонового переопроса → снова конец: то же опустошение', () => {
    expect(run([card, end, loading, end])).toBe(1);
  });
});
