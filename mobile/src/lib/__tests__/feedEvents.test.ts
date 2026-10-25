/**
 * Аналитика v2, волна 1: смена ленты и конец колоды. Ошибка здесь не видна ни на одном экране:
 * она проявляется рядом в отчёте — переход, посчитанный дважды или не там, и «лента кончилась»
 * у человека, у которого просто медленная сеть.
 */
import { deckEndEdge } from '../feedEvents';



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
