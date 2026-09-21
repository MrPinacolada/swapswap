import { Image } from 'expo-image';
import { memo, useMemo, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { GlassPicture } from '../../lib/glassBand';
import { GLASS_BAND_H, glassBandGeometry, glassBandMode, glassWash } from '../../lib/glassBand';

/** Альфа-кромка стекла: 2×144, белый с альфой 0 → 1 на верхних 40 (`scripts/glass-edge.py`).
 *  Красится в цвет заливки через `tintColor`; растягивается на нижние `height` карточки. */
const EDGE = require('../../assets/glass-edge.png') as number;

/** Кросс-фейд полосы при смене кадра: та же длительность, что у фото в `Img`. */
const TRANSITION_MS = 180;

interface Props {
  /** Фото текущего кадра с серверной полосой и размерами превью (`ShopPicture`). У вещей Даром
   *  ничего этого нет — `null`, полоса рисуется заливкой. */
  picture?: GlassPicture | null;
  /** Blurhash текущего кадра: цвет заливки. Нет → цвет скрима (тёмное стекло). */
  blurhash?: string | null;
  /** Стабильный ключ ресайкла `expo-image` — по вещи/товару, БЕЗ номера кадра (B-82). */
  recyclingKey: string;
  /** Высота заливки на экране. Серверная полоса высоту не читает: она выровнена с фото. */
  height?: number;
  /** Верхняя карточка колоды качает полосу раньше соседей, как и фото. */
  priority?: 'low' | 'normal' | 'high';
}

/**
 * Нижняя полоса-стекло карточки (D-0.20, `lib/glassBand`): фото под тёмным стеклом 3 pt / 10 %,
 * 144 pt, мягкая кромка 40. Одно `expo-image` в любом режиме, без `expo-blur` и blur-вью:
 *
 *   - `image` — пред-размытая полоса с бэка (`band_url`, скрим уже в ней), выровненная с фото по
 *     размерам превью и замеру карточки (`glassBandGeometry`). Пока карточка не измерена, не
 *     рисуется ничего (заливка на один кадр мигнула бы под настоящей полосой). Если после замера
 *     полосу с фото не совместить (фото уже карточки, низ обрезан) или она не скачалась —
 *     заливка.
 *   - `wash` — альфа-кромка, покрашенная `tintColor` в цвет низа фото из blurhash'а под тем же
 *     скримом; ровно `height` pt.
 *
 * Компонент чисто презентационный и `memo`: единственный собственный стейт — замер карточки и
 * флаг «полоса не скачалась»; во время драга колоды не перерисовывается (карточка едет
 * transform'ом, layout не меняется). `pointerEvents="none"` — тапы и жесты ловит дека.
 */
export const GlassBand = memo(function GlassBand({
  picture = null,
  blurhash = null,
  recyclingKey,
  height = GLASS_BAND_H,
  priority,
}: Props) {
  const [card, setCard] = useState<{ width: number; height: number } | null>(null);
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const wash = useMemo(() => glassWash(blurhash), [blurhash]);
  const mode = glassBandMode(picture);
  const bandUrl = picture?.band_url ?? null;
  const geometry =
    mode === 'image' && picture && card && bandUrl !== failedUrl
      ? glassBandGeometry(card, picture)
      : null;
  // Серверная полоса ждёт замера карточки; всё остальное — заливка сразу.
  const pending = mode === 'image' && card === null;

  return (
    <View
      style={StyleSheet.absoluteFill}
      pointerEvents="none"
      onLayout={(e) => {
        const { width, height: h } = e.nativeEvent.layout;
        setCard((prev) => (prev && prev.width === width && prev.height === h ? prev : { width, height: h }));
      }}
    >
      {geometry && bandUrl ? (
        <Image
          // Ключ кэша без query, как у `Img`: подписанные ссылки меняют подпись при каждой выдаче.
          source={{ uri: bandUrl, cacheKey: bandUrl.split('?')[0] }}
          style={{
            position: 'absolute',
            left: geometry.left,
            bottom: 0,
            width: geometry.width,
            height: geometry.height,
          }}
          contentFit="fill"
          cachePolicy="memory-disk"
          transition={TRANSITION_MS}
          recyclingKey={`${recyclingKey}-band`}
          priority={priority}
          onError={() => setFailedUrl(bandUrl)}
          accessible={false}
        />
      ) : pending ? null : (
        <Image
          source={EDGE}
          style={[styles.wash, { height, opacity: wash.opacity }]}
          contentFit="fill"
          tintColor={wash.color}
          recyclingKey={`${recyclingKey}-wash`}
          accessible={false}
        />
      )}
    </View>
  );
});

const styles = StyleSheet.create({
  // `width: '100%'`, а не только left/right: у картинки есть свой размер (2 px), и Yoga берёт его.
  // Плотность — по кадру (`glassWash`): 92 % по цвету из хэша, 66 % скримом без него.
  wash: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    width: '100%',
  },
});
