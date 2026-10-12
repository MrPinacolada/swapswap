<script setup lang="ts">
import MbCollage from './MbCollage.vue'
import { INTRO } from '../../lib/moodboard/content'

/** Шаг 0: что получишь, сколько займёт, что понадобится, одна строка о SWAP (гейт PM 10.10). */
defineProps<{ closed: boolean }>()
const emit = defineEmits<{ start: [] }>()
</script>

<template>
  <div class="intro">
    <MbCollage />
    <h1 class="intro__h mb-focus" tabindex="-1">{{ INTRO.title }}</h1>
    <p class="intro__lead">{{ INTRO.lead }}</p>

    <dl class="intro__facts">
      <div v-for="f in INTRO.facts" :key="f.h" class="intro__fact">
        <dt>{{ f.h }}</dt>
        <dd>{{ f.t }}</dd>
      </div>
    </dl>

    <div v-if="closed" class="mb-note intro__closed" role="status">
      <b>{{ INTRO.closedTitle }}</b>
      <span>{{ INTRO.closedText }}</span>
    </div>
    <button v-else type="button" class="btn btn--primary btn--block" @click="emit('start')">
      {{ INTRO.start }}
    </button>

    <p class="intro__swap">{{ INTRO.swap }}</p>
  </div>
</template>

<style scoped>
.intro {
  display: grid;
  gap: clamp(1rem, 3vw, 1.3rem);
}
.intro__h {
  margin-top: 0.4rem;
  font-size: clamp(2.3rem, 1.6rem + 3.2vw, 3.6rem);
  line-height: 0.98;
  letter-spacing: -0.035em;
}
.intro__h:focus {
  outline: none;
}
.intro__lead {
  font-size: var(--step-1);
  line-height: 1.45;
  color: var(--ink);
  max-width: 34ch;
}
.intro__facts {
  display: grid;
  gap: 0.9rem;
  margin: 0.3rem 0 0.4rem;
}
.intro__fact {
  display: grid;
  gap: 0.15rem;
  padding-top: 0.8rem;
  border-top: 1px solid var(--line);
}
.intro__fact dt {
  font-weight: 700;
}
.intro__fact dd {
  margin: 0;
  color: var(--muted);
  max-width: 46ch;
}
.intro__closed {
  font-size: var(--step-0);
}
.intro__swap {
  font-size: var(--step--1);
  color: var(--muted);
}
</style>
