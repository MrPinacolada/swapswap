/**
 * «Поделиться образом» картинкой (8, `TodayNew`): единственная точка входа в `expo-sharing` и
 * `expo-file-system`.
 *
 * Зачем пакет: `Share` из React Native на Android отдаёт только текст, картинку в системный лист
 * без файла на устройстве не передать (владелец 20.10: «если более лёгкого варианта нет — ставь
 * пакет»). Файл кладём в кэш, отдаём листу и удаляем: копия кадра на телефоне не остаётся
 * (license-гейт 20.10).
 *
 * Тот же класс ловушки, что у `nativeBlur.ts`: `expo-sharing` приехал в новую сборку, а OTA
 * публикуется всем живым линиям из одного бандла. Импорт пакета на сборке без нативной части
 * роняет приложение на старте (`requireNativeModule('ExpoSharing')` бросает при загрузке модуля),
 * поэтому наличие спрашиваем у ядра явно и грузим только через `require`. Нет модуля — `null`, и
 * экран делится как раньше (iOS — картинкой через `Share`, Android — текстом).
 *
 * ⚠️ Имена пакетов — строковые литералы: по ним матчится `jest.mock`.
 */
import { requireOptionalNativeModule } from 'expo-modules-core';

type Sharing = typeof import('expo-sharing');
type FileSystem = typeof import('expo-file-system');

function load(): { sharing: Sharing; fs: FileSystem } | null {
  try {
    // Имена модулей в ядре, а не имена npm-пакетов: `ExpoSharing` и `FileSystem`.
    if (requireOptionalNativeModule('ExpoSharing') == null) return null;
    if (requireOptionalNativeModule('FileSystem') == null) return null;
    return {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      sharing: require('expo-sharing') as Sharing,
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      fs: require('expo-file-system') as FileSystem,
    };
  } catch {
    return null;
  }
}

const native = load();

/** Есть ли в этой сборке шаринг файлом. Одна ветка на сборку, без выбора на лету. */
export const FILE_SHARING = native != null;

/**
 * Скачивает картинку в кэш и открывает системный лист «Поделиться». `false` — модуля в сборке нет,
 * вызывающий делится по-старому. Ошибку сети или листа пробрасывает: тост показывает экран.
 */
export async function shareImageFile(url: string, dialogTitle: string, base = 'swap-look'): Promise<boolean> {
  if (native == null) return false;
  const { sharing, fs } = native;
  // Имя видно в листе и в мессенджере. Мудборд — `swap-mood` (волна 5, 8.3): без имени и даты.
  const name = `${base}-${Date.now()}.jpg`;
  const file = await fs.File.downloadFileAsync(url, new fs.File(fs.Paths.cache, name));
  try {
    await sharing.shareAsync(file.uri, { mimeType: 'image/jpeg', UTI: 'public.jpeg', dialogTitle });
  } finally {
    try {
      file.delete();
    } catch {
      // Кэш система чистит сама; не удалили сейчас — не повод ломать шаринг.
    }
  }
  return true;
}
