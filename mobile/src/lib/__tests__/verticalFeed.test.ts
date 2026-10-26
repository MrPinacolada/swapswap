import { exitKind, exitVelocity, glassScrimAlpha, SCROLL_MIN_MS, ViewTracker } from '../verticalFeed';

function tracker() {
  let seq = 0;
  return new ViewTracker(() => ++seq);
}

describe('вертикальная лента: сигналы', () => {
  it('пролистнутое дольше 0,5 с — скип, но только когда ушла на две позиции', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.show(2, 1, 900); // первая была на экране 900 мс
    expect(t.due(1, false).skips).toEqual([]);
    t.show(3, 2, 1200);
    const due = t.due(2, false);
    expect(due.skips.map((r) => r.id)).toEqual([1]);
    expect(due.skips[0]?.firstDwell).toBe(900);
    expect(due.skips[0]?.seq).toBe(1);
    // Повторно не уходит; вторая была на экране 300 мс — пролёт, строкой просмотров.
    const rest = t.due(5, true);
    expect(rest.skips).toEqual([]);
    expect(rest.views.map((r) => r.id)).toEqual([2]);
  });

  it('перед следующей страницей уходит всё накопленное, кроме вещи на экране (5.2)', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.show(2, 1, 900); // первая ушла на одну позицию — без страницы она бы ещё ждала
    t.show(3, 2, 1800); // вторая тоже пролистнута, третья на экране
    const due = t.due(2, true, true);
    expect(due.skips.map((r) => r.id)).toEqual([1, 2]);
    expect(t.due(2, true, true).skips).toEqual([]); // вещь на экране так и не ушла скипом
    expect(t.due(2, true).skips).toEqual([]); // 0 мс на экране у неё пока не набралось
  });

  it('пролёт быстрее 0,5 с — строка просмотров, не скип', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.show(2, 1, SCROLL_MIN_MS - 100);
    t.show(3, 2, 2000);
    const due = t.due(2, false);
    expect(due.skips).toEqual([]);
    expect(due.views.map((r) => r.id)).toEqual([1]);
  });

  it('вернулась до отправки — та же строка, возврат посчитан', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.show(2, 1, 400);
    t.show(1, 0, 600); // назад
    t.show(2, 1, 1000); // снова вперёд: 400 + 400 = 800 мс у первой
    t.show(3, 2, 1100);
    const due = t.due(2, false);
    expect(due.skips.map((r) => [r.id, r.totalMs, r.returns])).toEqual([[1, 800, 1]]);
  });

  it('пауза не считается временем на экране', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.setPaused(true, 300); // шторка перехода
    t.setPaused(false, 5000);
    t.show(2, 1, 5100);
    expect(t.get(1)?.totalMs).toBe(400);
  });

  it('плюс без сердца — строка просмотров; сердце и крестик — ничего', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.markPlus(1, 'other');
    t.show(2, 1, 2000);
    t.markPlus(2, 'heart');
    t.show(3, 2, 4000);
    t.markDismissed(3, true);
    t.show(4, 3, 6000);
    const due = t.due(3, true);
    expect(due.skips).toEqual([]);
    expect(due.views.map((r) => r.id)).toEqual([1]);
  });

  it('уход из выдачи: прошлые — пропуском, вещь на экране — просмотром (перепроверка 26.10)', () => {
    const t = tracker();
    t.show(1, 0, 0);
    t.show(2, 1, 3000);
    const due = t.leave(1, 6000);
    expect(due.skips.map((r) => r.id)).toEqual([1]);
    expect(due.views.map((r) => r.id)).toEqual([2]);
    expect(due.views[0]?.totalMs).toBe(3000);
    expect(t.leave(1, 7000).views).toEqual([]); // второй раз не пишется
  });

  it('скорость жеста: pt/с на iOS, px/мс на Android', () => {
    expect(exitVelocity(1.8, 'ios', 3)).toBe(1800);
    expect(exitVelocity(-5.4, 'android', 3)).toBe(1800);
    expect(exitVelocity(undefined, 'ios', 3)).toBeNull();
    expect(exitVelocity(99, 'ios', 3)).toBe(20_000);
    expect(exitKind(1800)).toBe('flick');
    expect(exitKind(300)).toBe('drag');
  });

  it('подложка темнеет на светлом кадре и не трогает тёмный', () => {
    // Однотонные blurhash'и 1×1: #f0f0f0 и #0a0a0a.
    const whiteish = '00Rp8-';
    const blackish = '001Cf=';
    expect(glassScrimAlpha(whiteish)).toBeGreaterThan(0.3);
    expect(glassScrimAlpha(blackish)).toBe(0);
    expect(glassScrimAlpha(null)).toBe(0.3);
    expect(glassScrimAlpha(whiteish, 'top')).toBeGreaterThan(0.3);
    expect(glassScrimAlpha(blackish, 'top')).toBe(0);
  });
});
