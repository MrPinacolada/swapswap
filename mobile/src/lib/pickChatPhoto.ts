import * as ImagePicker from 'expo-image-picker';

import type { PhotoFile } from '../types/photo';
import { assetToJpegFile, MAX_PHOTO_BYTES } from './pickItemPhotos';

/** Сколько кадров можно выбрать за раз (D-80, UX-гейт). Не пять, как у карточки вещи: чат — не
 *  витрина, пять плиток подряд читаются как стена, а последовательная отправка по мобильной сети
 *  ощущается как зависание. Три покрывают «общий вид + бирка + дефект». */
export const MAX_CHAT_PHOTOS = 3;

export interface ChatPick {
  photos: PhotoFile[];
  /** Хотя бы один кадр пропущен из-за размера — вызывающий говорит об этом вслух. */
  skippedBig: boolean;
  canceled: boolean;
}

/**
 * Выбрать фото для чата — из галереи или с камеры.
 *
 * Камера нужна именно здесь и прямо сейчас: половина сценариев это «вот подъезд» и «вот пакет
 * у двери», снятые на месте. Гнать человека сначала в галерею было бы лишним шагом ровно там,
 * где он стоит на улице.
 *
 * Каждый кадр перекодируется в чистый JPEG тем же путём, что фото вещи: iOS отдаёт из галереи
 * HEIC, а бэк принимает только JPEG/PNG. Слишком тяжёлый кадр пропускается, остальная пачка
 * уходит — один плохой файл не должен ронять выбор целиком.
 */
export async function pickChatPhotos(source: 'gallery' | 'camera'): Promise<ChatPick> {
  if (source === 'camera') {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) return { photos: [], skippedBig: false, canceled: true };
  }
  const res =
    source === 'camera'
      ? await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 1 })
      : await ImagePicker.launchImageLibraryAsync({
          mediaTypes: ['images'],
          quality: 1,
          allowsMultipleSelection: true,
          selectionLimit: MAX_CHAT_PHOTOS,
        });
  if (res.canceled) return { photos: [], skippedBig: false, canceled: true };

  const photos: PhotoFile[] = [];
  let skippedBig = false;
  for (const asset of res.assets.slice(0, MAX_CHAT_PHOTOS)) {
    if (asset.fileSize != null && asset.fileSize > MAX_PHOTO_BYTES) {
      skippedBig = true;
      continue;
    }
    try {
      photos.push(await assetToJpegFile(asset));
    } catch {
      // один нечитаемый кадр не отменяет остальные
    }
  }
  return { photos, skippedBig, canceled: false };
}
