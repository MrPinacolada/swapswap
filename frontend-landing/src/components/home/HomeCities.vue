<script setup lang="ts">
import ArtImage from './ArtImage.vue'
// Города (концепт 2026-09-26): Казань во всю ширину, рваный верх, записка с городами.
</script>

<template>
  <section class="city">
    <ArtImage name="city-kazan" alt="Набережная Казани на закате" position="50% 60%" class="city__img" />
    <div class="city__edge" aria-hidden="true"></div>
    <div class="city__note">
      <p>Москва · Санкт-Петербург · Казань</p>
    </div>
  </section>
</template>

<style scoped>
.city { position: relative; height: clamp(300px, 33vw, 600px); overflow: hidden; }
.city__img { position: absolute; inset: 0; }
.city__edge {
  position: absolute;
  top: -1px;
  left: 0;
  right: 0;
  height: 24px;
  background: var(--bg);
  clip-path: polygon(
    0 0, 100% 0, 100% 50%, 94% 80%, 88% 40%, 82% 75%, 76% 35%, 70% 70%, 64% 40%, 58% 85%, 52% 40%,
    46% 70%, 40% 30%, 34% 75%, 28% 45%, 22% 80%, 16% 35%, 10% 70%, 4% 45%, 0 70%
  );
}
.city__note {
  position: absolute;
  right: var(--gutter);
  bottom: clamp(36px, 5vw, 64px);
  max-width: calc(100% - 40px);
  background: var(--bg);
  padding: 14px 22px 16px;
  transform: rotate(-2deg);
  box-shadow: 0 20px 40px -18px rgba(0, 0, 0, 0.5);
}
.city__note p { font-family: var(--font-hand); font-size: clamp(22px, 2.6vw, 34px); line-height: 1.2; }
</style>
