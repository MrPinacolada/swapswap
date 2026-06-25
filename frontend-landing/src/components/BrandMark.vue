<script setup lang="ts"></script>

<template>
  <span class="brand">
    <span class="brand__icon" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="22" height="22" fill="none">
        <path
          d="M7 8h9l-2.4-2.4M17 16H8l2.4 2.4"
          stroke="currentColor"
          stroke-width="2.1"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </span>
    <span class="brand__word">swap</span>
  </span>
</template>

<style scoped>
.brand { display: inline-flex; align-items: center; gap: 0.5rem; }
.brand__icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  background: var(--primary-deep);
  color: #fff;
}
.brand__word {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 1.4rem;
  letter-spacing: -0.01em;
  color: var(--ink);
}
</style>
