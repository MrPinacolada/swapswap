<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { createEvent, getCities, getEvent, updateEvent } from '../api/events'
import type { EventFormData } from '../api/events'
import { fromLocalInput, toLocalInput } from '../lib/format'
import { toast } from '../stores/toast'

const route = useRoute()
const router = useRouter()
const editId = computed(() => (route.params.id ? Number(route.params.id) : null))
const isEdit = computed(() => editId.value !== null)

const cities = ref<string[]>([])
const busy = ref(false)
const loadError = ref(false) // QS-L23: edit-mode fetch failed → show a recover card, not a blank form
const currentCover = ref<string | null>(null)

const form = ref({
  title: '',
  description: '',
  city: '',
  address: '',
  lat: '',
  lon: '',
  starts_at: '',
  ends_at: '',
})
const cover = ref<File | null>(null)

onMounted(async () => {
  try {
    cities.value = await getCities()
  } catch (e) {
    toast.err(e)
  }
  const id = editId.value
  if (id != null) {
    try {
      const ev = await getEvent(id)
      form.value = {
        title: ev.title,
        description: ev.description ?? '',
        city: ev.city,
        address: ev.address,
        lat: String(ev.lat),
        lon: String(ev.lon),
        starts_at: toLocalInput(ev.starts_at),
        ends_at: toLocalInput(ev.ends_at),
      }
      currentCover.value = ev.cover_image_url
    } catch (e) {
      loadError.value = true // QS-L23: don't leave a blank «Редактировать» form on a fetch failure
      toast.err(e)
    }
  }
})

function onFile(e: Event): void {
  cover.value = (e.target as HTMLInputElement).files?.[0] ?? null
}

async function save(): Promise<void> {
  if (busy.value) return
  const f = form.value
  if (!f.title || !f.city || !f.address || !f.starts_at || !f.ends_at) {
    toast.warn('Заполни название, город, адрес и даты.')
    return
  }
  // QS-M18 (B-65): Number('') === 0 (NOT NaN), so blank coordinates used to submit as 0,0 — a pin in
  // the Gulf of Guinea. Require non-empty inputs + plausible ranges before building the payload.
  const latStr = f.lat.trim()
  const lonStr = f.lon.trim()
  if (latStr === '' || lonStr === '') {
    toast.warn('Укажи широту и долготу (скопируй из Яндекс.Карт).')
    return
  }
  const lat = Number(latStr)
  const lon = Number(lonStr)
  if (Number.isNaN(lat) || Number.isNaN(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) {
    toast.warn('Широта −90…90, долгота −180…180 (скопируй из Яндекс.Карт).')
    return
  }
  if (new Date(f.starts_at) >= new Date(f.ends_at)) {
    toast.warn('Начало должно быть раньше конца.')
    return
  }
  // QS-L24 (B-65): a past end means the event is already over (publish would immediately auto-END it).
  if (new Date(f.ends_at).getTime() <= Date.now()) {
    toast.warn('Событие уже прошло — проверь дату окончания.')
    return
  }
  busy.value = true
  const payload: EventFormData = {
    title: f.title.trim(),
    description: f.description.trim() || undefined,
    city: f.city,
    address: f.address.trim(),
    lat,
    lon,
    starts_at: fromLocalInput(f.starts_at),
    ends_at: fromLocalInput(f.ends_at),
    cover: cover.value,
  }
  try {
    const id = editId.value
    if (id != null) await updateEvent(id, payload)
    else await createEvent(payload)
    toast.ok(isEdit.value ? 'Сохранено' : 'Черновик создан — опубликуй его в списке')
    void router.push('/events')
  } catch (e) {
    toast.err(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page-head">
    <h1>{{ isEdit ? 'Редактировать эвент' : 'Новый эвент' }}</h1>
    <RouterLink class="btn ghost" to="/events">← К списку</RouterLink>
  </div>

  <div v-if="loadError" class="card form">
    <p>Не удалось загрузить эвент. Попробуй ещё раз.</p>
    <div class="row"><RouterLink class="btn ghost" to="/events">← К списку</RouterLink></div>
  </div>

  <form v-else class="card form" @submit.prevent="save">
    <div class="field">
      <label for="title">Название *</label>
      <input id="title" v-model="form.title" maxlength="120" placeholder="Своп-встреча в Хамовниках" />
    </div>

    <div class="field">
      <label for="desc">Описание</label>
      <textarea id="desc" v-model="form.description" maxlength="2000" placeholder="Что взять, как найти вход, формат встречи…" />
    </div>

    <div class="grid-2">
      <div class="field">
        <label for="city">Город *</label>
        <select id="city" v-model="form.city">
          <option value="" disabled>Выбери город</option>
          <option v-for="c in cities" :key="c" :value="c">{{ c }}</option>
        </select>
      </div>
      <div class="field">
        <label for="addr">Адрес *</label>
        <input id="addr" v-model="form.address" maxlength="300" placeholder="ул. Льва Толстого, 16" />
      </div>
    </div>

    <div class="grid-2">
      <div class="field">
        <label for="lat">Широта *</label>
        <input id="lat" v-model="form.lat" inputmode="decimal" placeholder="55.7340" />
        <span class="hint">Скопируй координаты из Яндекс.Карт (ПКМ → «Что здесь?»).</span>
      </div>
      <div class="field">
        <label for="lon">Долгота *</label>
        <input id="lon" v-model="form.lon" inputmode="decimal" placeholder="37.5890" />
      </div>
    </div>

    <div class="grid-2">
      <div class="field">
        <label for="s">Начало *</label>
        <input id="s" v-model="form.starts_at" type="datetime-local" />
      </div>
      <div class="field">
        <label for="e">Конец *</label>
        <input id="e" v-model="form.ends_at" type="datetime-local" />
      </div>
    </div>

    <div class="field">
      <label for="cover">Обложка</label>
      <img v-if="currentCover && !cover" :src="currentCover" class="cover-preview" alt="" />
      <input id="cover" type="file" accept="image/jpeg,image/png" @change="onFile" />
      <span class="hint">JPEG или PNG, до 8 МБ. Фото площадки — лучше, чем без обложки.</span>
    </div>

    <div class="row">
      <button class="btn rose" type="submit" :disabled="busy">
        {{ busy ? 'Сохраняю…' : isEdit ? 'Сохранить' : 'Создать черновик' }}
      </button>
      <RouterLink class="btn ghost" to="/events">Отмена</RouterLink>
    </div>
  </form>
</template>

<style scoped>
.form {
  padding: 24px;
  max-width: 720px;
}
.form .row {
  margin-top: 8px;
}
.form .row .btn {
  text-decoration: none;
}
.cover-preview {
  width: 180px;
  border-radius: var(--r-md);
  margin-bottom: 8px;
}
</style>
