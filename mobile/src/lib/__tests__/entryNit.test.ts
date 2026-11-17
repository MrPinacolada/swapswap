import { forgetEntryNit, readEntryNit, rememberEntryNit } from '../entryNit';

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

describe('entryNit', () => {
  it('lives three days and is forgotten on tap', async () => {
    const now = Date.now();
    await rememberEntryNit(42, true);
    expect(await readEntryNit(now)).toEqual({ answerId: 42, worn: true });
    expect(await readEntryNit(now + 4 * 86_400_000)).toBeNull();
    await forgetEntryNit();
    expect(await readEntryNit(now)).toBeNull();
  });
});
