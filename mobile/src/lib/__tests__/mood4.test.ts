import {
  applyPatch,
  mergePatches,
  newOrder,
  nextMark,
  parseHeight,
  resumeIndex,
  toggleChoice,
  toggleLimit,
} from '../mood4';
import type { Mood4Answers, Mood4Catalog, Mood4Limits } from '../../types/style';

const LIM: Mood4Limits = {
  skirt: [],
  dress: [],
  heel: [],
  metal: [],
  cwant: [],
  cno: [],
  noOwn: '',
  height: null,
};

function answers(over: Partial<Mood4Answers> = {}): Mood4Answers {
  return { order: [], r: {}, tok: {}, q: {}, open: '', lim: LIM, ...over };
}

describe('анкета v4: правила теста 4', () => {
  it('порядок — 14 ядровых первыми, все 28 по разу', () => {
    const styles = Array.from({ length: 28 }, (_, i) => ({
      id: `T${i + 1}`,
      core: i % 2 === 0,
      name: '',
      words: [],
      pal: [],
      img: '',
    }));
    const order = newOrder({ styles } as unknown as Mood4Catalog, () => 0.3);
    expect(order).toHaveLength(28);
    expect(new Set(order).size).toBe(28);
    const core = new Set(styles.filter((s) => s.core).map((s) => s.id));
    expect(order.slice(0, 14).every((id) => core.has(id))).toBe(true);
  });

  it('слово: да → нет → снято', () => {
    expect(nextMark(undefined)).toBe('yes');
    expect(nextMark('yes')).toBe('no');
    expect(nextMark('no')).toBeNull();
  });

  it('чипы: до двух, лишний вытесняет ранний; один — замена', () => {
    expect(toggleChoice(['a', 'b'], 'c', 2)).toEqual(['b', 'c']);
    expect(toggleChoice(['a'], 'a', 2)).toEqual([]);
    expect(toggleChoice(['a'], 'b', 1)).toEqual(['b']);
  });

  it('«не ношу» отдельно, цвета «хочу» и «не надену» исключают друг друга', () => {
    expect(toggleLimit({ ...LIM, skirt: ['мини'] }, 'skirt', 'не ношу', false)).toEqual({ skirt: ['не ношу'] });
    expect(toggleLimit({ ...LIM, skirt: ['не ношу'] }, 'skirt', 'миди', false)).toEqual({ skirt: ['миди'] });
    expect(toggleLimit({ ...LIM, cno: ['белый', 'серый'] }, 'cwant', 'белый', false)).toEqual({
      cwant: ['белый'],
      cno: ['серый'],
    });
    expect(toggleLimit({ ...LIM, heel: ['средний'] }, 'heel', 'высокий', true)).toEqual({ heel: ['высокий'] });
  });

  it('рост: пусто — снят, вне 130–210 — не шлём', () => {
    expect(parseHeight('')).toBeNull();
    expect(parseHeight('168')).toBe(168);
    expect(parseHeight('99')).toBeUndefined();
    expect(parseHeight('1,6')).toBeUndefined();
  });

  it('правки сливаются и ложатся на ответы как на сервере', () => {
    const p = mergePatches({ r: { T1: 'yes' }, tok: { T1: { серый: 'yes' } } }, { r: { T2: 'no' }, tok: { T1: { белый: 'no' } } });
    const a = applyPatch(answers({ r: { T3: 'try' }, tok: { T1: { серый: 'no' } } }), p);
    expect(a.r).toEqual({ T1: 'yes', T2: 'no', T3: 'try' });
    expect(a.tok.T1).toEqual({ серый: 'yes', белый: 'no' });
    expect(applyPatch(a, { r: { T1: null }, tok: { T1: { серый: null } } }).r.T1).toBeUndefined();
  });

  it('порядок ставится один раз', () => {
    expect(applyPatch(answers({ order: ['T1'] }), { order: ['T2'] }).order).toEqual(['T1']);
  });

  it('продолжение — с первого неотвеченного', () => {
    expect(resumeIndex(answers({ order: ['A', 'B', 'C'], r: { A: 'yes' } }))).toBe(1);
    expect(resumeIndex(answers({ order: ['A', 'B'], r: { A: 'yes', B: 'no' } }))).toBe(1);
  });
});
