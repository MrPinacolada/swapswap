<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import MoodReportsTab from '../components/MoodReportsTab.vue'
import StylistReportsTab from '../components/StylistReportsTab.vue'
import { SubNav, type SubNavItem } from '../components/ui'

// Жалобы: на ответы Нити (волна 4, 5.3) и на коллаж мудборда (волна 5, 9.4). Жалобы на людей
// (D-63) были частью линии Даром и сняты вместе с ней 25.10. Раздел в адресе (`?section=`), как
// вкладки «Моды».
type Section = 'stylist' | 'mood'
const route = useRoute()
const router = useRouter()
const pick = (v: unknown): Section => (v === 'mood' ? 'mood' : 'stylist')
const section = ref<Section>(pick(route.query.section))
const sections: SubNavItem[] = [
  { key: 'stylist', label: 'Нить' },
  { key: 'mood', label: 'Мудборд' },
]
function setSection(next: string): void {
  section.value = pick(next)
  void router.replace({ query: section.value === 'stylist' ? {} : { section: section.value } })
}
</script>

<template>
  <div class="page-head">
    <h1>Жалобы</h1>
  </div>

  <SubNav
    :items="sections"
    :model-value="section"
    aria-label="Разделы жалоб"
    class="sections"
    @update:model-value="setSection"
  />

  <StylistReportsTab v-if="section === 'stylist'" />
  <MoodReportsTab v-else />
</template>

<style scoped>
.sections {
  margin-bottom: var(--s-5);
}
</style>
