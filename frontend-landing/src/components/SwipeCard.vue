<script setup lang="ts">
defineProps<{
  title: string
  geo: string
  dist: string
  points: number
  emoji: string
  tone?: 'warm' | 'sage' | 'clay' | 'plum'
}>()
</script>

<template>
  <article class="card" :class="`card--${tone ?? 'warm'}`">
    <div class="card__photo" aria-hidden="true">
      <span class="card__emoji">{{ emoji }}</span>
    </div>
    <span class="pill pill--points card__pts">+{{ points }} балла</span>
    <div class="card__meta">
      <p class="card__title">{{ title }}</p>
      <p class="card__geo">{{ geo }} · {{ dist }}</p>
    </div>
  </article>
</template>

<style scoped>
.card {
  position: relative;
  width: 100%;
  border-radius: var(--r-xl);
  background: var(--surface);
  box-shadow: var(--shadow-card);
  overflow: hidden;
  border: 1px solid var(--line);
}
.card__photo {
  aspect-ratio: 4 / 3;
  display: grid;
  place-items: center;
  background: linear-gradient(150deg, #f0e6d6, #e7d8c2);
}
.card--warm .card__photo { background: linear-gradient(150deg, #f6e7d6, #eccdb4); }
.card--sage .card__photo { background: linear-gradient(150deg, #dfe9df, #c3d8c7); }
.card--clay .card__photo { background: linear-gradient(150deg, #f1ddd0, #e3bca6); }
.card--plum .card__photo { background: linear-gradient(150deg, #e7dfe2, #d3c2cb); }
.card__emoji {
  font-size: clamp(3rem, 9vw, 4.4rem);
  filter: drop-shadow(0 6px 12px rgba(44, 42, 38, 0.18));
}
.card__pts {
  position: absolute;
  top: 12px;
  left: 12px;
  box-shadow: var(--shadow-accent);
}
.card__meta { padding: 0.85rem 1rem 1rem; }
.card__title { font-weight: 600; font-size: var(--step-0); }
.card__geo { color: var(--muted); font-size: var(--step--1); margin-top: 0.15rem; }
</style>
