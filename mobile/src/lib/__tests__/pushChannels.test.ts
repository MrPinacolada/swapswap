/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а фабрики мока
   читают состояние из `let` над ними: тестируемый модуль обязан импортироваться ПОСЛЕ. */
/**
 * Набор Android-каналов. Единственная НЕОБРАТИМАЯ часть релиза: importance, звук и вибрация
 * существующего канала приложением больше не меняются. Ошиблись — нужен `deal_v2` и потеря
 * пользовательской настройки у всех, кто её трогал. Поэтому набор заперт тестом, а не ревью.
 */
const created: { id: string; name: string; importance: number }[] = [];
let osName = 'android';

jest.mock('react-native', () => ({
  get Platform() {
    return { OS: osName };
  },
}));

jest.mock('expo-notifications', () => ({
  __esModule: true,
  AndroidImportance: { HIGH: 4, DEFAULT: 3, LOW: 2 },
  AndroidNotificationVisibility: { PRIVATE: 0 },
  setNotificationChannelAsync: (id: string, opts: { name: string; importance: number }) => {
    created.push({ id, name: opts.name, importance: opts.importance });
    return Promise.resolve(null);
  },
}));

import { ensurePushChannels, RELEASE_1_CHANNEL_IDS, __resetPushChannelsForTests } from '../pushChannels';
import { PUSH_CHANNEL } from '../pushCopy';

beforeEach(() => {
  created.length = 0;
  osName = 'android';
  __resetPushChannelsForTests();
});

describe('ensurePushChannels', () => {
  it('создаёт ровно четыре канала релиза 1', async () => {
    await ensurePushChannels();
    expect(created.map((c) => c.id)).toEqual(['deal', 'chat', 'items', 'billing']);
    expect(RELEASE_1_CHANNEL_IDS).toEqual(['deal', 'chat', 'items', 'billing']);
  });

  it('канала discovery («Подборки») нет — категория едет релизом 2', async () => {
    // Создать его заранее = повесить человеку в системных настройках тумблер от неработающей
    // фичи, а importance после создания уже не изменить.
    await ensurePushChannels();
    expect(created.some((c) => c.id === 'discovery')).toBe(false);
  });

  it('важность зафиксирована: сделки и чат — HIGH, вещи и примерка — DEFAULT', async () => {
    await ensurePushChannels();
    const byId = Object.fromEntries(created.map((c) => [c.id, c.importance]));
    expect(byId).toEqual({ deal: 4, chat: 4, items: 3, billing: 3 });
  });

  it('названия каналов = будущим подписям тумблеров в приложении', async () => {
    // Расхождение имени в системных настройках и в приложении читается как два разных
    // выключателя на одно и то же.
    await ensurePushChannels();
    expect(created.map((c) => c.name)).toEqual(['Важное', 'Сообщения', 'Магазины и события', 'Образы и примерка']);
    // id каналов вшиты в сборку и не меняются (importance после создания не перенастроить),
    // а имена — меняются: в них не осталось Даром.
    expect(created.map((c) => c.id)).toEqual(['deal', 'chat', 'items', 'billing']);
  });

  it('каждый канал из реестра текстов реально создаётся', async () => {
    await ensurePushChannels();
    const ids = new Set(created.map((c) => c.id));
    for (const id of Object.values(PUSH_CHANNEL)) {
      expect(ids.has(id)).toBe(true);
    }
  });

  it('за запуск создаются один раз, даже если позвали дважды', async () => {
    await ensurePushChannels();
    await ensurePushChannels();
    expect(created).toHaveLength(4);
  });

  it('на iOS каналов нет вообще', async () => {
    osName = 'ios';
    await ensurePushChannels();
    expect(created).toHaveLength(0);
  });
});
