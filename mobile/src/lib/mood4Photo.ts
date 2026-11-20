/**
 * Фото для мудбордов (SPEC v4, шаг 7, Г6): сжатие на телефоне до 1600 px по большей стороне, JPEG
 * 0.85 — лечит БАГ-3 (полный кадр с камеры не проходил через VPN за 20 с). Ожидание загрузки —
 * по размеру файла, а не общим потолком.
 */
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';

import { MAX_PHOTO_BYTES } from './pickItemPhotos';
import type { PhotoFile } from '../types/photo';

export const MOOD_PHOTO_MAX = 1600;
const BASE_MS = 15_000;
/** Медленный мобильный аплоад с запасом: ~40 КБ/с. */
const BYTES_PER_MS = 40;
const CAP_MS = 120_000;
/** JPEG 0.85 фотографии — около 0.3 байта на пиксель (с запасом). Размер читаем не с диска: модуль
 *  файловой системы есть не во всех нативных сборках, а OTA едет на все. */
const BYTES_PER_PIXEL = 0.35;

export interface MoodPhoto {
  file: PhotoFile;
  /** Потолок ожидания для этой загрузки. */
  timeoutMs: number;
}

export type MoodPick =
  | { kind: 'ok'; photo: MoodPhoto }
  | { kind: 'canceled' }
  | { kind: 'denied'; blocked: boolean }
  | { kind: 'too_big' }
  | { kind: 'failed' };

export function uploadTimeout(bytes: number): number {
  return Math.min(CAP_MS, BASE_MS + Math.ceil(bytes / BYTES_PER_MS));
}

async function prepare(asset: ImagePicker.ImagePickerAsset): Promise<MoodPhoto> {
  const ctx = ImageManipulator.manipulate(asset.uri);
  const w = asset.width || 0;
  const h = asset.height || 0;
  if (w >= h && w > MOOD_PHOTO_MAX) ctx.resize({ width: MOOD_PHOTO_MAX });
  else if (h > w && h > MOOD_PHOTO_MAX) ctx.resize({ height: MOOD_PHOTO_MAX });
  const rendered = await ctx.renderAsync();
  const saved = await rendered.saveAsync({ compress: 0.85, format: SaveFormat.JPEG });
  const bytes = Math.ceil((saved.width || MOOD_PHOTO_MAX) * (saved.height || MOOD_PHOTO_MAX) * BYTES_PER_PIXEL);
  return { file: { uri: saved.uri, name: 'photo.jpg', type: 'image/jpeg' }, timeoutMs: uploadTimeout(bytes) };
}

async function finish(res: ImagePicker.ImagePickerResult): Promise<MoodPick> {
  if (res.canceled) return { kind: 'canceled' };
  const asset = res.assets[0];
  if (!asset) return { kind: 'canceled' };
  if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES * 4) return { kind: 'too_big' };
  try {
    return { kind: 'ok', photo: await prepare(asset) };
  } catch {
    return { kind: 'failed' };
  }
}

/** Одно фото из галереи. Исходник крупнее 8 МБ тоже годится: после сжатия он лёгкий. */
export async function pickMoodPhoto(): Promise<MoodPick> {
  try {
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 1 });
    return await finish(res);
  } catch {
    return { kind: 'failed' };
  }
}

/** Одно фото системной камерой. */
export async function shootMoodPhoto(): Promise<MoodPick> {
  let perm: ImagePicker.PermissionResponse;
  try {
    perm = await ImagePicker.requestCameraPermissionsAsync();
  } catch {
    return { kind: 'failed' };
  }
  if (!perm.granted) return { kind: 'denied', blocked: !perm.canAskAgain };
  try {
    const res = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 });
    return await finish(res);
  } catch {
    return { kind: 'failed' };
  }
}
