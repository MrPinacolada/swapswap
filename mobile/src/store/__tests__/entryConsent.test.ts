/**
 * SWAP 2.0, волна 1, шаг 1 (§1.1, §1.3): галки экрана номера и версия согласий.
 *
 * Галки едут в `/auth/verify` только обе сразу — иначе сервер оставит гейт после входа. Версию
 * согласий клиент берёт из отдельной ручки; угадывание по первому юр-документу — запасной путь
 * для сервера без этой ручки (иначе бамп версии в день релиза запер бы вход).
 */
const getConsentVersion = jest.fn();
const getLegalDocuments = jest.fn();

jest.mock('../../api/legal', () => ({
  getConsentVersion: () => getConsentVersion(),
  getLegalDocuments: () => getLegalDocuments(),
}));

// eslint-disable-next-line import/first
import { useConsent } from '../consent';
// eslint-disable-next-line import/first
import { entryConsentPayload, useEntryConsent } from '../entryConsent';

beforeEach(() => {
  useEntryConsent.getState().reset();
  getConsentVersion.mockReset();
  getLegalDocuments.mockReset();
});

describe('галки экрана номера', () => {
  it('без обеих галок ничего не шлём', () => {
    expect(entryConsentPayload('2.0')).toBeUndefined();
    useEntryConsent.getState().set('pd', true);
    expect(entryConsentPayload('2.0')).toBeUndefined();
  });

  it('обе галки — тело для verify без хэшей документов', () => {
    useEntryConsent.getState().set('pd', true);
    useEntryConsent.getState().set('terms', true);
    const body = entryConsentPayload('2.0');
    expect(body).toMatchObject({ version: '2.0', pd: true, terms: true });
    expect(Object.keys(body ?? {}).sort()).toEqual(['pd', 'platform', 'terms', 'version']);
  });

  it('сброс забывает галки (следующий человек на этом телефоне)', () => {
    useEntryConsent.getState().set('pd', true);
    useEntryConsent.getState().reset();
    expect(useEntryConsent.getState()).toMatchObject({ pd: false, terms: false });
  });
});

describe('версия согласий', () => {
  it('берётся из отдельной ручки', async () => {
    getConsentVersion.mockResolvedValue({ version: '2.0' });
    await useConsent.getState().loadVersion();
    expect(useConsent.getState().version).toBe('2.0');
    expect(getLegalDocuments).not.toHaveBeenCalled();
  });

  it('без ручки на сервере — прежнее угадывание по документам', async () => {
    getConsentVersion.mockRejectedValue(new Error('404'));
    getLegalDocuments.mockResolvedValue([{ version: '1.0' }]);
    await useConsent.getState().loadVersion();
    expect(useConsent.getState().version).toBe('1.0');
  });
});
