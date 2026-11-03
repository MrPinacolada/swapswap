/**
 * Видео первого образа заранее в кэш (владелец 03.11, D-187). Вход 30.10 (iPhone): ролик был готов
 * и дошёл до раскрытия, но на мобильной сети не успел начаться — человек видел только фото. Экран
 * ожидания качает файл, раскрытие играет его с телефона и удаляет, уходя: копия ролика с телом не
 * остаётся на устройстве (то же правило, что у «Поделиться», `nativeSharing.ts`).
 *
 * Та же ловушка, что у `nativeSharing.ts`: модуль файлов спрашиваем у ядра явно и грузим через
 * `require`. Нет модуля — `null`, раскрытие идёт по ссылке, как раньше.
 *
 * ⚠️ Имя пакета — строковый литерал `'expo-file-system'`: по нему матчится `jest.mock`.
 */
import { requireOptionalNativeModule } from 'expo-modules-core';

type FileSystem = typeof import('expo-file-system');

function load(): FileSystem | null {
  try {
    if (requireOptionalNativeModule('FileSystem') == null) return null;
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    return require('expo-file-system') as FileSystem;
  } catch {
    return null;
  }
}

const fs = load();

/** Умеет ли сборка класть ролик в кэш. */
export const REVEAL_VIDEO_CACHE = fs != null;

const jobs = new Map<number, Promise<string | null>>();
const done = new Map<number, string>();

function fileFor(lookId: number) {
  return new fs!.File(fs!.Paths.cache, `reveal-${lookId}.mp4`);
}

/** Качает ролик образа в кэш один раз на образ. `null` — модуля нет или скачать не вышло. */
export function prefetchRevealVideo(lookId: number, url: string): Promise<string | null> {
  const running = jobs.get(lookId);
  if (running) return running;
  if (fs == null) return Promise.resolve(null);
  const job = (async () => {
    try {
      const target = fileFor(lookId);
      if (target.exists) target.delete();
      const file = await fs.File.downloadFileAsync(url, target);
      done.set(lookId, file.uri);
      return file.uri;
    } catch {
      jobs.delete(lookId); // следующий вызов попробует ещё раз
      return null;
    }
  })();
  jobs.set(lookId, job);
  return job;
}

/** Локальный адрес уже скачанного ролика или `null`. */
export function cachedRevealVideo(lookId: number): string | null {
  return done.get(lookId) ?? null;
}

/** Удаляет ролик образа с телефона. */
export function dropRevealVideo(lookId: number): void {
  jobs.delete(lookId);
  done.delete(lookId);
  if (fs == null) return;
  try {
    const f = fileFor(lookId);
    if (f.exists) f.delete();
  } catch {
    // Кэш система чистит сама; не удалили сейчас — не повод ломать экран.
  }
}
