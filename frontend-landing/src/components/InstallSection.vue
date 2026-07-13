<script setup lang="ts">
import { ref } from 'vue'
import InstallSteps from './InstallSteps.vue'
import { useLegalModal } from '../lib/useLegalModal'
import { APK_URL, APK_VERSION, APK_BUILD_DATE, APK_SHA256, APK_READY, isUpdateVisit } from '../lib/apk'

const { open } = useLegalModal()

// Read once on setup: when the user arrives from the in-app "new version" prompt
// (`?from=update`), we lead with the update banner. No router — just the query.
const fromUpdate = ref(isUpdateVisit())

const badges = ['Подписано ключом', 'Данные в России · 152-ФЗ', 'Мимо магазина это норма']
</script>

<template>
  <section id="install" class="section">
    <div class="container">
      <div class="install">
        <div class="install__pitch reveal">
          <h2>Как скачать. <span class="q">Ничего страшного.</span></h2>
          <p class="lead">
            SWAP живёт мимо Google Play, как приложения российских банков. Это обычно и безопасно.
            Дальше по шагам.
          </p>

          <div v-if="fromUpdate" class="update" role="status">
            <span class="update__glyph" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="20" height="20" focusable="false">
                <path
                  d="M20 11a8 8 0 1 0-1.6 4.8M20 5v6h-6"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="2"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </span>
            <p class="update__text">
              Вышло обновление. Скачай и установи поверх,
              <strong>твои данные сохранятся.</strong>
            </p>
          </div>

          <a
            v-if="APK_READY"
            :href="APK_URL"
            class="btn btn--primary install__btn"
          >Скачать APK</a>
          <span
            v-else
            class="btn btn--primary install__btn install__btn--soon"
            aria-disabled="true"
          >Скоро будет доступно</span>

          <p class="install__version">
            Версия {{ APK_VERSION }} · сборка от {{ APK_BUILD_DATE }}
          </p>
          <!-- QS-M11: integrity fingerprint — a user can verify the sideloaded APK before installing. -->
          <p v-if="APK_SHA256" class="install__hash">
            SHA-256: <code>{{ APK_SHA256 }}</code>
          </p>
          <p class="install__micro">Android · ~50 МБ · 18+ · без регистрации в магазине</p>

          <p class="install__consent">
            Скачивая приложение, вы соглашаетесь с
            <button type="button" class="install__legal" @click="open('privacy')">Политикой конфиденциальности</button>
            и
            <button type="button" class="install__legal" @click="open('tos')">Пользовательским соглашением</button>.
          </p>
          <ul class="badges">
            <li v-for="b in badges" :key="b">{{ b }}</li>
          </ul>
        </div>

        <div class="install__steps reveal">
          <InstallSteps />
        </div>
      </div>

      <p class="install__note reveal">
        <strong>У тебя Xiaomi?</strong> Один раз разреши установку из неизвестных источников в
        настройках, и забудешь об этом. Каждую версию мы подписываем криптографическим ключом, как и
        приложения в магазинах: выйдем в RuStore и Google Play, перейдёшь туда ради удобства.
      </p>
    </div>
  </section>
</template>

<style scoped>
.install {
  display: grid;
  gap: clamp(2rem, 5vw, 4rem);
  align-items: start;
}
@media (min-width: 840px) {
  .install { grid-template-columns: 0.92fr 1.08fr; }
}

.install__pitch { max-width: 46ch; }
.install__pitch h2 { font-size: var(--step-3); }
.q { color: var(--accent-deep); }
.install__pitch .lead { margin-top: 0.9rem; }

/* Update banner — a quiet trust strip, not a loud alert. Green carries the
   brand's "second-life / renewal" semantic; the «данные сохранятся» line is
   the load-bearing trust copy, so it gets weight. */
.update {
  margin-top: 1.4rem;
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0.75rem;
  align-items: start;
  padding: 0.85rem 1rem;
  border-radius: var(--r-md);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--give) 32%, var(--line));
}
.update__glyph {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: var(--r-pill);
  background: color-mix(in srgb, var(--give) 14%, var(--surface));
  color: var(--give-deep); /* #2f5e4e on tinted surface ≈ 6.5:1 */
}
.update__text {
  font-size: var(--step--1);
  line-height: 1.5;
  color: var(--ink); /* AAA on --surface */
  align-self: center;
}
.update__text strong { font-weight: 700; color: var(--give-deep); }

.install__btn { margin-top: 1.6rem; padding-inline: 2rem; }

/* Version badge — reuses the modal's version-pill affordance so it reads as the
   site's established "version" cue. --primary-deep on --surface-sunk ≈ 5.6:1. */
.install__version {
  margin-top: 0.85rem;
  display: inline-flex;
  font-size: var(--step--1);
  font-weight: 600;
  color: var(--primary-deep);
  background: var(--surface-sunk);
  padding: 0.3em 0.8em;
  border-radius: var(--r-pill);
}
/* QS-L25: no APK configured → the CTA reads as a disabled «soon» chip, never an inert link. */
.install__btn--soon { opacity: 0.55; pointer-events: none; }
/* QS-M11: the integrity fingerprint — monospace, wraps, quiet. */
.install__hash {
  margin-top: 0.6rem;
  max-width: 44ch;
  font-size: var(--step--2, 0.78rem);
  color: var(--muted);
  word-break: break-all;
}
.install__hash code { font-family: monospace; }

.install__micro { margin-top: 0.7rem; font-size: var(--step--1); color: var(--muted); }
.install__consent {
  margin-top: 0.55rem;
  max-width: 44ch;
  font-size: var(--step--1);
  line-height: 1.5;
  color: var(--muted); /* #6b5e64 on --bg = 5.27:1 (AA) */
}
.install__legal {
  appearance: none;
  border: 0;
  background: none;
  padding: 0;
  font: inherit;
  color: var(--primary-deep); /* on --bg = 5.73:1 */
  font-weight: 600;
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--primary-deep) 35%, transparent);
  text-underline-offset: 3px;
  cursor: pointer;
  transition: text-decoration-color var(--dur-1) var(--ease-out);
}
.install__legal:hover { text-decoration-color: var(--primary-deep); }

.badges { list-style: none; padding: 0; margin: 1.5rem 0 0; display: flex; flex-wrap: wrap; gap: 0.5rem; }
.badges li {
  font-size: var(--step--1);
  font-weight: 600;
  padding: 0.42em 0.85em;
  border-radius: var(--r-pill);
  background: var(--surface);
  box-shadow: inset 0 0 0 1.5px var(--line);
  color: var(--ink);
}

.install__steps { padding-top: 0.2rem; }

.install__note {
  margin-top: clamp(1.8rem, 4vw, 2.6rem);
  padding: 1.2rem 1.4rem;
  border-radius: var(--r-md);
  background: var(--surface-sunk);
  font-size: var(--step--1);
  max-width: 74ch;
}
</style>
