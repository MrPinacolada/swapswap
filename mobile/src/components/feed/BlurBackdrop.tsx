import { Image } from 'expo-image';
import { memo, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { blurCacheKey, TEXT_BLUR_PT } from '../../lib/glassBand';
import { color } from '../../theme';

const TRANSITION_MS = 180;

interface Props {
  /** Текущий кадр карточки: подложка — его размытая копия. Нет — подложки нет. */
  photoUrl: string | null;
  /** Как кадр лежит в карточке (`cardPhotoFit`) — копия ложится так же. */
  fit: 'cover' | 'contain';
  contentPosition: 'top' | 'center' | undefined;
  /** Где лежит сама подложка в координатах карточки и размер карточки; до замера — ничего. */
  origin: { x: number; y: number } | null;
  card: { width: number; height: number } | null;
  /** Скругление родителя: подложка повторяет его форму (пилюля у кнопки). */
  radius: number;
  /** Часть родителя (в его координатах) — для фигурного стекла по строкам; нет — весь родитель. */
  rect?: { x: number; y: number; w: number; h: number } | null;
  /** Стабильный ключ ресайкла по вещи/товару + роль подложки. */
  recyclingKey: string;
}

/**
 * Владелец 28.09: у блока «бренд + название» и у «Подробнее» своя подложка — матовый блюр
 * без тонировки, по форме самого элемента (полосы-стекла под подписью больше нет,
 * `CARD_TEXT_GLASS`).
 *
 * Кладётся ПЕРВЫМ ребёнком элемента и растягивается на него (`absoluteFill` + то же скругление),
 * поэтому форму берёт у родителя сама. Внутри — тот же кадр карточки, сдвинутый на положение
 * подложки в карточке, чтобы под буквами было ровно то, что под ними на фото, только размыто.
 * Блюр — фильтр `expo-image` (как у клиентской полосы), не blur-вью: работает и на Android.
 */
export const BlurBackdrop = memo(function BlurBackdrop({
  photoUrl,
  fit,
  contentPosition,
  origin,
  card,
  radius,
  recyclingKey,
  rect = null,
}: Props) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  if (!photoUrl || photoUrl === failedUrl || !origin || !card) return null;
  return (
    <View
      pointerEvents="none"
      style={[
        rect
          ? { position: 'absolute', left: rect.x, top: rect.y, width: rect.w, height: rect.h }
          : StyleSheet.absoluteFill,
        styles.clip,
        { borderRadius: radius },
        // Вписанный квадратный кадр лежит на фоне карточки — поля копии того же цвета.
        fit === 'contain' ? styles.surface : null,
      ]}
    >
      <Image
        // Свой ключ кэша: с общим размытая копия подменила бы само фото карточки.
        source={{ uri: photoUrl, cacheKey: blurCacheKey(photoUrl, TEXT_BLUR_PT) }}
        style={{
          position: 'absolute',
          left: -(origin.x + (rect?.x ?? 0)),
          top: -(origin.y + (rect?.y ?? 0)),
          width: card.width,
          height: card.height,
        }}
        contentFit={fit}
        contentPosition={contentPosition ?? 'center'}
        blurRadius={TEXT_BLUR_PT}
        cachePolicy="memory-disk"
        transition={TRANSITION_MS}
        // С адресом кадра: блюр — преобразование картинки, и переиспользованная вьюха без смены
        // ключа показала бы прежний битмап (B-82, см. `GlassBand`).
        recyclingKey={`${recyclingKey}-${blurCacheKey(photoUrl, TEXT_BLUR_PT)}`}
        onError={() => setFailedUrl(photoUrl)}
        accessible={false}
      />
    </View>
  );
});

const styles = StyleSheet.create({
  clip: { overflow: 'hidden' },
  surface: { backgroundColor: color.surface },
});
