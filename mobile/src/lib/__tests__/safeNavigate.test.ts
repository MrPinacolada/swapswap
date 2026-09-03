/**
 * Инцидент 02.09.2026: `useNavigation()` внутри `BottomSheetModal` бросает прямо в рендере
 * («Couldn't find a navigation object»), корневой ErrorBoundary снимает всё дерево. Здесь под
 * тестом чистая часть лечения — выбор навигатора и переход, который не имеет права выбросить.
 */
import { pickNavigator, safeNavigate, type Navigator } from '../safeNavigate';

function nav(): Navigator & { calls: unknown[][] } {
  const calls: unknown[][] = [];
  return {
    calls,
    navigate: ((...args: unknown[]) => {
      calls.push(args);
    }) as Navigator['navigate'],
  };
}

describe('pickNavigator', () => {
  it('берёт первого пригодного кандидата', () => {
    const local = nav();
    const root = nav();
    expect(pickNavigator([{ nav: local }, { nav: root }])).toBe(local);
  });

  it('пропускает пустые контексты и доходит до рефа', () => {
    const ref = nav();
    // Ровно ситуация из шторки: оба навигационных контекста undefined.
    expect(pickNavigator([{ nav: undefined }, { nav: undefined }, { nav: ref, ready: true }])).toBe(
      ref,
    );
  });

  it('не берёт неготовый navigationRef', () => {
    const ref = nav();
    expect(pickNavigator([{ nav: undefined }, { nav: ref, ready: false }])).toBeNull();
  });

  it('не берёт объект без navigate', () => {
    expect(pickNavigator([{ nav: {} }, { nav: { navigate: 'нет' } }])).toBeNull();
  });

  it('пустой список — null, а не исключение', () => {
    expect(pickNavigator([])).toBeNull();
  });

  it('null и не-объекты не считаются навигаторами', () => {
    expect(pickNavigator([{ nav: null }, { nav: 42 }, { nav: 'nav' }])).toBeNull();
  });
});

describe('safeNavigate', () => {
  it('зовёт navigate с именем и параметрами', () => {
    const n = nav();
    expect(safeNavigate(n, 'LegalDoc', { slug: 'privacy' })).toBe(true);
    expect(n.calls).toEqual([['LegalDoc', { slug: 'privacy' }]]);
  });

  it('без параметров тоже работает', () => {
    const n = nav();
    expect(safeNavigate(n, 'Tabs')).toBe(true);
    expect(n.calls).toEqual([['Tabs', undefined]]);
  });

  it('нет навигатора — false, без исключения', () => {
    expect(safeNavigate(null, 'LegalDoc', { slug: 'tos' })).toBe(false);
    expect(safeNavigate(undefined, 'LegalDoc')).toBe(false);
  });

  it('navigate бросил (маршрута нет / контейнер размонтирован) — false, без исключения', () => {
    const broken: Navigator = {
      navigate: (() => {
        throw new Error('The action NAVIGATE was not handled by any navigator');
      }) as Navigator['navigate'],
    };
    expect(() => safeNavigate(broken, 'LegalDoc', { slug: 'privacy' })).not.toThrow();
    expect(safeNavigate(broken, 'LegalDoc', { slug: 'privacy' })).toBe(false);
  });
});
