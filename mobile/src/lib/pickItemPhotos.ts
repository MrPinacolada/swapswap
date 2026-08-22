import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';

import type { PhotoFile } from '../api/items';

export const MAX_PHOTOS = 5; // mirrors backend Settings.max_photos
export const MAX_PHOTO_BYTES = 8 * 1024 * 1024; // mirrors backend Settings.max_photo_bytes
const RESIZE_OVER = 1600; // re-encode resizes only if wider than this (backend re-caps to 1200)

/**
 * Re-encode ОДИН выбранный asset в чистый JPEG `file://` для multipart-части. Обязательный шаг
 * перед любой отправкой фото на бэк: iOS отдаёт из галереи HEIC, а бэк принимает только
 * JPEG/PNG (`services/images.py`). Заодно ужимает очень широкие исходники (бэк всё равно
 * пере-кодирует и режет до 1200).
 */
export async function assetToJpegFile(asset: ImagePicker.ImagePickerAsset): Promise<PhotoFile> {
  const ctx = ImageManipulator.manipulate(asset.uri);
  if (asset.width && asset.width > RESIZE_OVER) ctx.resize({ width: RESIZE_OVER });
  const rendered = await ctx.renderAsync();
  const saved = await rendered.saveAsync({ compress: 0.85, format: SaveFormat.JPEG });
  return { uri: saved.uri, name: 'photo.jpg', type: 'image/jpeg' };
}

/**
 * Повернуть уже подготовленный кадр на 90° по часовой (owner 2026-08-01: снятое боком нечем было
 * поправить, приходилось перефотографировать).
 *
 * Возвращает НОВЫЙ файл — manipulator пишет результат отдельно, исходный остаётся в кэше и
 * подчищается системой. Каждый поворот это ещё одно JPEG-перекодирование, поэтому compress выше
 * (0.92 против 0.85 при выборе): человек может крутить кадр несколько раз подряд, и потери не
 * должны копиться. Практически это неважно — бэк всё равно пере-кодирует и режет до 1200px.
 */
export async function rotateJpeg(uri: string): Promise<PhotoFile> {
  const ctx = ImageManipulator.manipulate(uri);
  ctx.rotate(90);
  const rendered = await ctx.renderAsync();
  const saved = await rendered.saveAsync({ compress: 0.92, format: SaveFormat.JPEG });
  return { uri: saved.uri, name: 'photo.jpg', type: 'image/jpeg' };
}

/**
 * Снять ОДИН кадр камерой (D-115, вариант «А» — системная камера).
 *
 * Почему один, а не серия: `launchCameraAsync` открывает системное приложение камеры и
 * закрывается после кадра — серия из него получается только повторным вызовом по кругу, где
 * каждая вещь стоит трёх тапов (затвор → «оставить» → «снять ещё»). Настоящая серия — это своя
 * камера на `expo-camera`, отдельная зависимость и новая нативная сборка; отложено владельцем в
 * бэклог осознанно, а не забыто.
 *
 * Отказ в разрешении возвращается РАЗЛИЧИМО. `once` — человек отказал, но спросить можно снова;
 * `blocked` — переспрашивать система больше не даст (iOS после первого «нет», Android после
 * «больше не спрашивать»), и единственный выход — настройки телефона. До сих пор в проекте это
 * не различали нигде: и аватар, и фото в чат на отказе просто молчат. Для аватара это терпимо,
 * для основного способа завести вещь — тупик без выхода.
 */
export interface CameraShot {
  photo: PhotoFile | null;
  /** null — разрешение есть. */
  denied: 'once' | 'blocked' | null;
  /** Кадр вышел тяжелее 8 МБ и не отправляется. */
  tooBig: boolean;
  canceled: boolean;
}

export async function shootItemPhoto(): Promise<CameraShot> {
  const perm = await ImagePicker.requestCameraPermissionsAsync();
  if (!perm.granted) {
    return {
      photo: null,
      denied: perm.canAskAgain ? 'once' : 'blocked',
      tooBig: false,
      canceled: false,
    };
  }
  const res = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
  if (res.canceled) return { photo: null, denied: null, tooBig: false, canceled: true };
  const asset = res.assets[0];
  if (!asset) return { photo: null, denied: null, tooBig: false, canceled: true };
  if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES) {
    return { photo: null, denied: null, tooBig: true, canceled: false };
  }
  try {
    return {
      photo: await assetToJpegFile(asset),
      denied: null,
      tooBig: false,
      canceled: false,
    };
  } catch {
    // Нечитаемый кадр — не отказ и не отмена: вызывающий скажет «не получилось, попробуй ещё».
    return { photo: null, denied: null, tooBig: false, canceled: false };
  }
}

/**
 * Pick up to `remaining` library photos, each re-encoded to a clean JPEG `file://` (handles iOS
 * HEIC → JPEG, resizes only if very large, guarantees a real file part for the multipart upload).
 * Over-8-МБ assets are skipped (flagged), a single unreadable asset never aborts the batch. Shared
 * by the upload flow (B-29) and B-39 resubmit so the encode logic lives in one place.
 */
export async function pickItemPhotos(
  remaining: number,
): Promise<{ photos: PhotoFile[]; skippedBig: boolean; canceled: boolean }> {
  const res = await ImagePicker.launchImageLibraryAsync({
    mediaTypes: ['images'],
    quality: 1,
    allowsMultipleSelection: true,
    selectionLimit: remaining,
  });
  if (res.canceled) return { photos: [], skippedBig: false, canceled: true };
  const photos: PhotoFile[] = [];
  let skippedBig = false;
  for (const asset of res.assets.slice(0, remaining)) {
    if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES) {
      skippedBig = true; // over 8 МБ → skip this one, keep the rest of the batch
      continue;
    }
    try {
      photos.push(await assetToJpegFile(asset));
    } catch {
      // skip one unreadable asset without aborting the whole selection
    }
  }
  return { photos, skippedBig, canceled: false };
}
