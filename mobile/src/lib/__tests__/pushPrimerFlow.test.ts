/**
 * Праймер уведомлений — единственная юридически несущая поверхность мобилки (D-129 §5.4), и до
 * этих тестов её не держало ничего: порядок шагов жил внутри `useCallback` в JSX-компоненте, а
 * компонентных тестов в проекте нет (jest настроен только на чистые TS-функции).
 *
 * Мысленный эксперимент, который здесь заперт: убери строку с согласием — раньше не покраснел бы
 * ни один тест, а трансграничная передача случилась бы раньше основания, которым мы её
 * оправдываем.
 */
import { allowDisabled, runPrimerAllow } from '../pushPrimerFlow';

function deps(over: Partial<Parameters<typeof runPrimerAllow>[0]> = {}) {
  const order: string[] = [];
  const base = {
    submitConsent: jest.fn(async () => {
      order.push('consent');
      return true;
    }),
    requestPermission: jest.fn(async () => {
      order.push('os-dialog');
      return 'granted' as const;
    }),
    register: jest.fn(() => {
      order.push('register');
    }),
    platform: 'android',
  };
  return { deps: { ...base, ...over }, order };
}

describe('runPrimerAllow', () => {
  it('спрашивает согласие ДО системного диалога и до запроса токена', async () => {
    const { deps: d, order } = deps();
    await runPrimerAllow(d);
    expect(order).toEqual(['consent', 'os-dialog', 'register']);
    expect(d.submitConsent).toHaveBeenCalledWith('android');
  });

  it('не теряет недоставленное согласие молча: сообщает о нём вызывающему', async () => {
    // Сбой сети здесь давал комбинацию, из которой человек не мог выбраться сам: разрешение ОС
    // выдано, токен на сервере живой, а согласия нет навсегда — и каждый пуш умирает на
    // серверном гарде. Экрана «Уведомления» в релизе 1 нет.
    const { deps: d } = deps({ submitConsent: jest.fn(async () => false) });
    const result = await runPrimerAllow(d);
    expect(result.consentSynced).toBe(false);
    // Флоу продолжается: диалог показать всё равно надо, согласие досылается очередью.
    expect(d.requestPermission).toHaveBeenCalled();
    expect(result.outcome).toBe('granted');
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

describe('allowDisabled', () => {
  it('без отмеченной галки согласия кнопка недоступна', () => {
    expect(allowDisabled({ consent: false, busy: false })).toBe(true);
    expect(allowDisabled({ consent: true, busy: false })).toBe(false);
  });

  it('во время отправки кнопка недоступна (защита от двойного нажатия)', () => {
    expect(allowDisabled({ consent: true, busy: true })).toBe(true);
  });
});
