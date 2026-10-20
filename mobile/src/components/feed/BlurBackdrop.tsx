import { Image } from 'expo-image';
import { memo, useState, type ReactNode } from 'react';
import { Platform, StyleSheet, View } from 'react-native';
import Reanimated, { useAnimatedStyle, type SharedValue } from 'react-native-reanimated';

import { blurCacheKey, TEXT_BLUR_PT } from '../../lib/glassBand';
import { color } from '../../theme';

/** Кадр карточки для подложки: адрес и то, как он лежит в карточке (`cardPhotoFit`). */
export interface BlurFrame {
  url: string;
  fit: 'cover' | 'contain';
  position: 'top' | 'center';
  /** Размер исходника в px, если известен (`pictures_meta`): нужен для честного радиуса на iOS. */
  w?: number | null;
  h?: number | null;
}

/** Исходник без размеров: превью воркера `shop_media` — 1200 px по длинной стороне. */
const FALLBACK_W = 1200;
const FALLBACK_H = 1600;

/**
 * Радиус размытия для expo-image так, чтобы на экране вышло `pt` точек. На iOS expo-image делит
 * `blurRadius` пополам и размывает декодированный исходник в его пикселях (SDImageBlurTransformer):
 * кадр 1200 px на ширине 390 pt при «20» давал ~3 pt — сквозь стекло читалось фото (impeccable
 * 20.10, «как будто вырезали»). На Android размытие идёт после уменьшения в 4 раза и и так крупное.
 */
function blurRadiusFor(f: BlurFrame, card: { width: number; height: number }, pt: number): number {
  if (Platform.OS !== 'ios') return TEXT_BLUR_PT;
  const sw = f.w && f.w > 0 ? f.w : FALLBACK_W;
  const sh = f.h && f.h > 0 ? f.h : FALLBACK_H;
  const kx = card.width / sw;
  const ky = card.height / sh;
  const ptPerPx = f.fit === 'contain' ? Math.min(kx, ky) : Math.max(kx, ky);
  return Math.round((2 * pt) / Math.max(ptPerPx, 0.05));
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
  /**
   * Кадры листаются вбок под неподвижной подложкой (вертикальная лента 2.0): слои соседних кадров
   * едут вместе со своими страницами по смещению скролла на UI-потоке, и под стеклом всегда то,
   * что под ним на фото, — в том числе посреди жеста (владелец 20.10: «размывание остаётся под
   * блоком с кнопками при листании»). `x` — смещение скролла, `page` — ширина страницы.
   */
  slide?: { x: SharedValue<number>; page: number } | null;
  /** Размытие в pt экрана (лента 2.0, холст: blur 20). Нет — прежний `TEXT_BLUR_PT` как в 1.x. */
  blurPt?: number;
}

/** Слой кадра `i`, сдвинутый туда, где сейчас его страница. */
function SlideLayer({ i, slide, children }: { i: number; slide: NonNullable<Props['slide']>; children: ReactNode }) {
  const style = useAnimatedStyle(() => ({ transform: [{ translateX: i * slide.page - slide.x.get() }] }));
  return <Reanimated.View style={[StyleSheet.absoluteFill, style]}>{children}</Reanimated.View>;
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
  slide = null,
  blurPt,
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
          const radius = blurPt ? blurRadiusFor(f, card, blurPt) : TEXT_BLUR_PT;
          const layer = (
            <Image
              key={f.url}
              // Свой ключ кэша: с общим размытая копия подменила бы само фото карточки.
              source={{ uri: f.url, cacheKey: blurCacheKey(f.url, radius) }}
              style={{
                position: 'absolute',
                left: -(origin.x + (rect?.x ?? 0)),
                top: -(origin.y + (rect?.y ?? 0)),
                width: card.width,
                height: card.height,
                opacity: visible || slide ? 1 : 0,
              }}
              contentFit={f.fit}
              contentPosition={f.position}
              blurRadius={radius}
              cachePolicy="memory-disk"
              // Без проявления: слой готов заранее и должен смениться в тот же кадр, что и фото.
              transition={0}
              priority={visible ? 'normal' : 'low'}
              // С адресом кадра: блюр — преобразование картинки, и переиспользованная вьюха без
              // смены ключа показала бы прежний битмап (B-82, см. `GlassBand`).
              recyclingKey={`${recyclingKey}-${blurCacheKey(f.url, radius)}`}
              onError={() => setFailed((prev) => new Set(prev).add(f.url))}
              accessible={false}
            />
          );
          // Под листанием видны все прогретые слои — каждый на месте своей страницы, лишнее
          // срезает рамка подложки.
          return slide ? (
            <SlideLayer key={f.url} i={i} slide={slide}>
              {layer}
            </SlideLayer>
          ) : (
            layer
          );
        })}
    </View>
  );
});

const styles = StyleSheet.create({
  clip: { overflow: 'hidden' },
  surface: { backgroundColor: color.surface },
});
