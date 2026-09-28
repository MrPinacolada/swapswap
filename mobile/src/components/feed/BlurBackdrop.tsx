import { Image } from 'expo-image';
import { memo, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { blurCacheKey, TEXT_BLUR_PT } from '../../lib/glassBand';
import { color } from '../../theme';

/** Кадр карточки для подложки: адрес и то, как он лежит в карточке (`cardPhotoFit`). */
export interface BlurFrame {
  url: string;
  fit: 'cover' | 'contain';
  position: 'top' | 'center';
}

interface Props {
  /** Все кадры карточки по порядку и текущий. Пусто — подложки нет. */
  frames: readonly BlurFrame[];
  index: number;
  /** Где лежит сама подложка в координатах карточки и размер карточки; до замера — ничего. */
  origin: { x: number; y: number } | null;
  card: { width: number; height: number } | null;
  /** Скругление родителя: подложка повторяет его форму. */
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
  frames,
  index,
  origin,
  card,
  radius,
  recyclingKey,
  rect = null,
}: Props) {
  // Прогрев (владелец 28.09: «блюр текста моргает при переключении фоток»). Слой кадра — своя
  // вьюха на адрес (иначе блюр не применяется заново, B-82), и новая вьюха пуста, пока кадр не
  // декодирован и не размыт. Поэтому слои текущего кадра, соседних (±1) и уже просмотренных
  // смонтированы заранее, а виден только текущий: листание — смена видимого слоя, без загрузки.
  // Показывать под текстом блюр ДРУГОГО кадра нельзя ни на миг — лучше голое фото.
  const [seen, setSeen] = useState<ReadonlySet<number>>(() => new Set([index]));
  if (!seen.has(index)) setSeen(new Set(seen).add(index));
  const [failed, setFailed] = useState<ReadonlySet<string>>(() => new Set());
  if (!origin || !card || frames.length === 0) return null;

  const warm = new Set(seen);
  for (const i of [index - 1, index, index + 1]) if (i >= 0 && i < frames.length) warm.add(i);
  const current = frames[index];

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
        current?.fit === 'contain' ? styles.surface : null,
      ]}
    >
      {[...warm]
        .sort((a, b) => a - b)
        .map((i) => {
          const f = frames[i];
          if (!f || failed.has(f.url)) return null;
          const visible = i === index;
          return (
            <Image
              key={f.url}
              // Свой ключ кэша: с общим размытая копия подменила бы само фото карточки.
              source={{ uri: f.url, cacheKey: blurCacheKey(f.url, TEXT_BLUR_PT) }}
              style={{
                position: 'absolute',
                left: -(origin.x + (rect?.x ?? 0)),
                top: -(origin.y + (rect?.y ?? 0)),
                width: card.width,
                height: card.height,
                opacity: visible ? 1 : 0,
              }}
              contentFit={f.fit}
              contentPosition={f.position}
              blurRadius={TEXT_BLUR_PT}
              cachePolicy="memory-disk"
              // Без проявления: слой готов заранее и должен смениться в тот же кадр, что и фото.
              transition={0}
              priority={visible ? 'normal' : 'low'}
              // С адресом кадра: блюр — преобразование картинки, и переиспользованная вьюха без
              // смены ключа показала бы прежний битмап (B-82, см. `GlassBand`).
              recyclingKey={`${recyclingKey}-${blurCacheKey(f.url, TEXT_BLUR_PT)}`}
              onError={() => setFailed((prev) => new Set(prev).add(f.url))}
              accessible={false}
            />
          );
        })}
    </View>
  );
});

const styles = StyleSheet.create({
  clip: { overflow: 'hidden' },
  surface: { backgroundColor: color.surface },
});
