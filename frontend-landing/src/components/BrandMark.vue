<script setup lang="ts"></script>

<template>
  <span class="brand">
    <img class="brand__icon" src="/swap-logo.svg" width="34" height="34" alt="" aria-hidden="true" />
    <span class="brand__word">swap</span>
  </span>
</template>

<style scoped>
.brand { display: inline-flex; align-items: center; gap: 0.5rem; }
.brand__icon {
  width: 34px;
  height: 34px;
  border-radius: 11px;
  object-fit: cover;
  display: block;
}
.brand__word {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 1.4rem;
  letter-spacing: -0.01em;
  color: var(--ink);
}
</style>
