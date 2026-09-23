import { Image } from 'expo-image';
import { memo, useMemo, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { GlassPicture } from '../../lib/glassBand';
import {
  blurCacheKey,
  GLASS_BAND_H,
  GLASS_BLUR_PT,
  GLASS_BLUR_SCRIM,
  glassBandGeometry,
  glassBandMode,
  glassBlurScrimAlpha,
  glassWash,
} from '../../lib/glassBand';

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
 * 144 pt, мягкая кромка 40. Три ступени, все на `expo-image`, без `expo-blur` и blur-вью:
 *
 *   - `blur` — серверной полосы ещё нет, но есть сам кадр: рисуем его ЕЩЁ РАЗ внутри обрезанного
 *     контейнера, сдвинув так, чтобы в полосу попал низ фото, и с `blurRadius`. Поверх — скрим
 *     той же кромкой. Работает на обеих платформах (это фильтр картинки, а не блюр экрана) и
 *     стоит один декод: размытый вариант кэшируется пайплайном по своему ключу.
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
  const photoUrl = picture?.url ?? null;
  const geometry =
    mode === 'image' && picture && card && bandUrl !== failedUrl
      ? glassBandGeometry(card, picture)
      : null;
  // Серверная полоса и клиентский блюр ждут замера карточки (блюру нужен сдвиг на её высоту);
  // заливка рисуется сразу.
  const pending = (mode === 'image' || mode === 'blur') && card === null;
  // Клиентская полоса: кадр не скачался — падаем на заливку, как и серверная.
  const blurred =
    mode === 'blur' && photoUrl && card && photoUrl !== failedUrl ? { url: photoUrl, card } : null;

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
      ) : blurred ? (
        <View style={[styles.clip, { height }]}>
          {/* Тот же кадр, сдвинутый вверх на высоту карточки минус полоса: в окно попадает
              ровно низ фото, как его показывает сама карточка (`cover` + `top`). */}
          <Image
            // Ключ кэша СВОЙ (не как у `Img`): expo-image кэширует уже ОБРАБОТАННЫЙ битмап по
            // `cacheKey`, и с общим ключом размытая копия подменяла собой само фото — карточка
            // уезжала в блюр целиком (симулятор 21.09).
            source={{ uri: blurred.url, cacheKey: blurCacheKey(blurred.url) }}
            style={{
              position: 'absolute',
              left: 0,
              top: -(blurred.card.height - height),
              width: blurred.card.width,
              height: blurred.card.height,
            }}
            contentFit="cover"
            contentPosition="top"
            blurRadius={GLASS_BLUR_PT}
            cachePolicy="memory-disk"
            transition={TRANSITION_MS}
            // Ключ ресайкла — С НОМЕРОМ КАДРА, в отличие от самого фото (B-82). Блюр здесь не
            // стиль, а ПРЕОБРАЗОВАНИЕ картинки: expo-image ставит трансформер в контекст загрузки
            // (ios/ImageView.swift, `createTransformPipeline`). Во вьюхе, которую переиспользуют,
            // смена только `source` оставляла прежний битмап и показывала НЕРАЗМЫТУЮ копию кадра —
            // резкая полоса под текстом на втором и следующих кадрах карточки (владелец 23.09,
            // Спортмастер). Смена ключа заставляет вьюху перезагрузиться с трансформером.
            // Мигания, из-за которого ключ фото держат стабильным, тут нет: полоса декоративная,
            // и её кросс-фейд в 180 мс не читается.
            recyclingKey={`${recyclingKey}-blur-${blurCacheKey(blurred.url)}`}
            priority={priority}
            onError={() => setFailedUrl(blurred.url)}
            accessible={false}
          />
          {/* Скрим той же кромкой, что у заливки: мягкий верх у ПОДЛОЖКИ (у блюра он резкий —
              масок в RN нет, см. `glassBandMode`). */}
          <Image
            source={EDGE}
            style={[styles.wash, { height, opacity: glassBlurScrimAlpha(blurhash) }]}
            contentFit="fill"
            tintColor={GLASS_BLUR_SCRIM}
            recyclingKey={`${recyclingKey}-scrim`}
            accessible={false}
          />
        </View>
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
  /** Окно клиентской полосы: всё, что выше, обрезается — внутри лежит целый кадр. */
  clip: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    overflow: 'hidden',
  },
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
