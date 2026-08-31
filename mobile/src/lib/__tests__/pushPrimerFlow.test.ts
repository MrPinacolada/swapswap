/**
 * Праймер уведомлений: что происходит по кнопке «Разрешить» (D-129 §5.4). Порядок шагов жил внутри
 * `useCallback` в JSX-компоненте, а компонентных тестов в проекте нет (jest настроен только на
 * чистые TS-функции) — поэтому он вынесен в `pushPrimerFlow.ts` и держится отсюда.
 *
 * ⚠️ ЧЕГО ЗДЕСЬ БОЛЬШЕ НЕТ. Раньше главным охраняемым инвариантом был порядок «согласие → диалог →
 * токен»: праймер был единственной поверхностью, где бралось согласие на трансграничную доставку,
 * и передача не имела права случиться раньше основания. 31.08 владелец свёл все трансграничные
 * согласия в одну галку на экране регистрации (D-129) — собирать в шторке стало нечего, и вместе с
 * согласием отсюда ушли `need`, `submitConsent`, `consentSynced` и `allowDisabled`.
 *
 * Если согласие когда-нибудь вернётся в шторку, вернуть придётся и тест на порядок: без него
 * «убери строку с согласием» снова не покраснеет ни одним тестом.
 */
import { runPrimerAllow } from '../pushPrimerFlow';

function deps(over: Partial<Parameters<typeof runPrimerAllow>[0]> = {}) {
  const order: string[] = [];
  const base = {
    requestPermission: jest.fn(async () => {
      order.push('os-dialog');
      return 'granted' as const;
    }),
    register: jest.fn(() => {
      order.push('register');
    }),
  };
  return { deps: { ...base, ...over }, order };
}

describe('runPrimerAllow', () => {
  it('поднимает системный диалог и регистрирует токен ровно в этом порядке', async () => {
    const { deps: d, order } = deps();
    const res = await runPrimerAllow(d);
    expect(res.outcome).toBe('granted');
    expect(order).toEqual(['os-dialog', 'register']);
  });

  it('не регистрирует токен, если разрешение не выдано', async () => {
    const { deps: d } = deps({ requestPermission: jest.fn(async () => 'denied' as const) });
    const result = await runPrimerAllow(d);
    expect(result.outcome).toBe('denied_os');
    expect(d.register).not.toHaveBeenCalled();
  });

  it('undetermined (диалог закрыли свайпом) — не грант', async () => {
    const { deps: d } = deps({ requestPermission: jest.fn(async () => 'undetermined' as const) });
    expect((await runPrimerAllow(d)).outcome).toBe('denied_os');
    expect(d.register).not.toHaveBeenCalled();
  });
});

describe('сборка без нативной части уведомлений', () => {
  it('не записывает отказ: диалога не было, отказываться было не от чего', async () => {
    const register = jest.fn();
    const requestPermission = jest.fn();
    const res = await runPrimerAllow({ requestPermission, register, supported: false });

    // `postponed` нетерминален: когда человек обновится на сборку с модулем, его спросят.
    expect(res.outcome).toBe('postponed');
    // И системный диалог даже не пытались поднять — поднимать нечем.
    expect(requestPermission).not.toHaveBeenCalled();
    expect(register).not.toHaveBeenCalled();
  });
});
