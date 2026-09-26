<script setup lang="ts">
import { computed } from 'vue'
import { artSources, type ArtName } from '../../lib/art'

/**
 * Иллюстрация главной: <picture> AVIF → WebP → JPEG с плейсхолдером.
 *
 * Плейсхолдер — копия картинки шириной 24 px (≈200 байт в манифесте) фоном самого <img>, поверх
 * среднего цвета кадра. Пока настоящая картинка в пути, на её месте размытый кадр тех же
 * цветов, а не пустая дыра; приехала — рисуется поверх фона, без подмены элементов и без JS.
 * Позиция фона = object-position, иначе на мобильном кропе плейсхолдер и кадр разъедутся.
 *
 * Бокс задаёт родитель (класс ложится на <picture>), картинка всегда заполняет его по cover.
 */
const props = withDefaults(
  defineProps<{
    name: ArtName
    alt: string
    /** Первый экран: грузить сразу и с высоким приоритетом. Остальное — лениво. */
    priority?: boolean
    position?: string
  }>(),
  { priority: false, position: '50% 50%' },
)

const a = computed(() => artSources(props.name))
const imgStyle = computed(() => ({
  objectPosition: props.position,
  backgroundColor: a.value.color,
  backgroundImage: `url(${a.value.lqip})`,
  backgroundPosition: props.position,
}))
</script>

<template>
  <picture class="art">
    <template v-if="a.mobile">
      <source :media="a.mobile.media" type="image/avif" :srcset="a.mobile.avif" />
      <source :media="a.mobile.media" type="image/webp" :srcset="a.mobile.webp" />
    </template>
    <source type="image/avif" :srcset="a.avif" :sizes="a.sizes" />
    <source type="image/webp" :srcset="a.webp" :sizes="a.sizes" />
    <img
      :src="a.jpg"
      :alt="alt"
      :width="a.w"
      :height="a.h"
      :loading="priority ? 'eager' : 'lazy'"
      :fetchpriority="priority ? 'high' : 'auto'"
      decoding="async"
      :style="imgStyle"
    />
  </picture>
</template>

<style scoped>
.art { display: block; }
.art img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  background-size: cover;
  background-repeat: no-repeat;
}
</style>
