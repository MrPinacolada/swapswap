/* eslint-disable import/first -- `jest.mock` поднимается выше импортов, а моки обязаны встать
   ДО загрузки `pickItemPhotos`: модуль тянет expo-пакеты на загрузке. */
/**
 * Контракт `shootItemPhoto`: у похода за кадром ПЯТЬ разных исходов, и вызывающий обязан их
 * различать. До 2026-09-11 их было четыре, а пятый — «камера не открылась» — не существовал как
 * значение: исключение из `launchCameraAsync` улетало наружу необработанным reject'ом, и на
 * экране не появлялось ничего. Владелец поймал это на Xiaomi («Can't connect to the camera»).
 *
 * Тест держит границу: НИ ОДИН путь не бросает, и каждый возвращает ровно один поднятый флаг —
 * иначе шторка выберет не ту ветку и скажет человеку неправду (например, «нет доступа» там, где
 * доступ есть, а сломана камера).
 */
const mockPicker = {
  requestCameraPermissionsAsync: jest.fn(),
  getCameraPermissionsAsync: jest.fn(),
  launchCameraAsync: jest.fn(),
  launchImageLibraryAsync: jest.fn(),
};

jest.mock('expo-image-picker', () => mockPicker);

jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: () => ({
      resize: () => undefined,
      renderAsync: async () => ({
        saveAsync: async () => ({ uri: 'file:///out.jpg' }),
      }),
    }),
  },
}));

import { cameraAccess, requestCameraAccess, shootItemPhoto } from '../pickItemPhotos';

const granted = { granted: true, canAskAgain: true };

beforeEach(() => {
  jest.clearAllMocks();
});

describe('shootItemPhoto', () => {
  it('падение запуска камеры возвращается как failed, а не как отмена и не как отказ', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue(granted);
    mockPicker.launchCameraAsync.mockRejectedValue(new Error('Camera not available'));

    const shot = await shootItemPhoto();

    expect(shot.failed).toBe(true);
    expect(shot.canceled).toBe(false);
    expect(shot.denied).toBeNull();
    expect(shot.photo).toBeNull();
  });

  it('падение самого запроса разрешения — тоже failed', async () => {
    mockPicker.requestCameraPermissionsAsync.mockRejectedValue(new Error('no native module'));

    const shot = await shootItemPhoto();

    expect(shot.failed).toBe(true);
    expect(shot.denied).toBeNull();
    expect(mockPicker.launchCameraAsync).not.toHaveBeenCalled();
  });

  it('человек закрыл камеру — это отмена, и она НЕ выглядит как авария', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue(granted);
    mockPicker.launchCameraAsync.mockResolvedValue({ canceled: true, assets: null });

    const shot = await shootItemPhoto();

    expect(shot.canceled).toBe(true);
    expect(shot.failed).toBe(false);
  });

  it('отказ в доступе различается по возможности переспросить', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue({
      granted: false,
      canAskAgain: true,
    });
    expect((await shootItemPhoto()).denied).toBe('once');

    mockPicker.requestCameraPermissionsAsync.mockResolvedValue({
      granted: false,
      canAskAgain: false,
    });
    const blocked = await shootItemPhoto();
    expect(blocked.denied).toBe('blocked');
    expect(blocked.failed).toBe(false);
    expect(mockPicker.launchCameraAsync).not.toHaveBeenCalled();
  });

  it('кадр тяжелее 8 МБ не едет и помечается отдельно', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue(granted);
    mockPicker.launchCameraAsync.mockResolvedValue({
      canceled: false,
      assets: [{ uri: 'file:///big.jpg', width: 4000, fileSize: 9 * 1024 * 1024 }],
    });

    const shot = await shootItemPhoto();

    expect(shot.tooBig).toBe(true);
    expect(shot.photo).toBeNull();
    expect(shot.failed).toBe(false);
  });

  it('снятый кадр приходит готовым JPEG-файлом и без единого поднятого флага', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue(granted);
    mockPicker.launchCameraAsync.mockResolvedValue({
      canceled: false,
      assets: [{ uri: 'file:///shot.heic', width: 3000, fileSize: 1024 }],
    });

    const shot = await shootItemPhoto();

    expect(shot.photo).toEqual({ uri: 'file:///out.jpg', name: 'photo.jpg', type: 'image/jpeg' });
    expect(shot.failed).toBe(false);
    expect(shot.canceled).toBe(false);
    expect(shot.tooBig).toBe(false);
    expect(shot.denied).toBeNull();
  });
});

/**
 * Состояние доступа читается ОТДЕЛЬНО от съёмки — этим разбирается авария: «камера занята» и
 * «доступ отозвали» лечатся в разных местах, и сказать одно вместо другого значит отправить
 * человека не туда (owner 2026-09-11: «проблема пермишенов может быть актуальна тем, кто мог
 * зайти и отозвать его руками»).
 */
describe('cameraAccess / requestCameraAccess', () => {
  it('чтение состояния НЕ показывает системное окно', async () => {
    mockPicker.getCameraPermissionsAsync.mockResolvedValue({ granted: true, canAskAgain: true });

    await expect(cameraAccess()).resolves.toBe('granted');
    expect(mockPicker.requestCameraPermissionsAsync).not.toHaveBeenCalled();
  });

  it('отозванный доступ различается по возможности переспросить', async () => {
    mockPicker.getCameraPermissionsAsync.mockResolvedValue({ granted: false, canAskAgain: true });
    await expect(cameraAccess()).resolves.toBe('once');

    mockPicker.getCameraPermissionsAsync.mockResolvedValue({ granted: false, canAskAgain: false });
    await expect(cameraAccess()).resolves.toBe('blocked');
  });

  it('сбой самой проверки — не отказ: отвечаем unknown, а не «доступа нет»', async () => {
    mockPicker.getCameraPermissionsAsync.mockRejectedValue(new Error('no native module'));

    // Иначе человек с рабочей камерой получил бы дорогу в настройки, где всё и так включено.
    await expect(cameraAccess()).resolves.toBe('unknown');
  });

  it('запрос доступа — один путь на всё приложение, через пикер', async () => {
    mockPicker.requestCameraPermissionsAsync.mockResolvedValue({
      granted: false,
      canAskAgain: false,
    });

    await expect(requestCameraAccess()).resolves.toBe('blocked');
    expect(mockPicker.requestCameraPermissionsAsync).toHaveBeenCalledTimes(1);
  });
});
