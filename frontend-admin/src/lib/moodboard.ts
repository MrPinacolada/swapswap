import type { MoodboardStatus } from '../api/moodboard'
import { NBSP } from './format'

// «Твой мудборд»: русские подписи для CRM, анкета v2.4 (docs/research/mood-2026-10-10/v2-4/).
// Подписи ответов сюда не копируются: карточка печатает `readable` с бэка (тот же data.json, что
// в пакете для ChatGPT). Здесь только то, что нужно списку, воронке и бейджам. Незнакомое
// значение печатается как есть: страница не должна падать на новом коде.

/** Прочерк в пустой ячейке. Короткое тире: длинное в текстах CRM не используем. */
export const DASH = '–'

export const STATUS: Record<MoodboardStatus, { label: string; cls: string }> = {
  DRAFT: { label: 'Черновик', cls: 'grey' },
  SUBMITTED: { label: 'Отправлена', cls: 'green' },
}
export function statusOf(s: string): { label: string; cls: string } {
  return STATUS[s as MoodboardStatus] ?? { label: s, cls: 'grey' }
}

/** Шаги анкеты v2.4, `step` = максимум достигнутого. У анкет прошлых версий номера значили другое. */
export const STEPS: Record<number, string> = {
  1: 'заявка',
  2: 'одежда',
  3: 'самоощущение',
  4: 'места',
  5: 'цвет',
  6: 'фото',
  7: 'животные',
  8: 'растения',
}
export const STEP_COUNT = 8

/**
 * Статус ответа для ChatGPT (ТЗ интерпретации v1.1): по нему модель решает, что попадёт в ядро
 * мудборда. Оператору бейдж показывает, как прочитан каждый ответ.
 */
export const MEANING: Record<string, { label: string; cls: string }> = {
  self: { label: 'это я', cls: 'green' },
  aspirational: { label: 'хочу', cls: 'warn' },
  aesthetic_like: { label: 'нравится', cls: 'grey' },
  practical: { label: 'практично', cls: 'grey' },
  limit: { label: 'граница', cls: 'rose' },
  not_for_me: { label: 'не моё', cls: 'rose' },
  observation: { label: 'наблюдение', cls: 'grey' },
  unknown: { label: 'без ответа', cls: 'grey' },
}
export function meaningOf(s: string | null | undefined): { label: string; cls: string } {
  return MEANING[s ?? 'unknown'] ?? { label: String(s), cls: 'grey' }
}

// ── Фото ──────────────────────────────────────────────────────────────────────────────────────

export const PHOTO_SLOTS: { kind: string; label: string }[] = [
  { kind: 'front', label: 'Анфас' },
  { kind: 'second', label: 'Второй портрет' },
]

// ── Воронка по экранам ────────────────────────────────────────────────────────────────────────

/** Паспорта 1–14: `n` = номер паспорта = порядок показа. Нужны только подписи воронки. */
const DIRECTIONS: Record<number, string> = {
  1: 'Холодный минимализм',
  2: 'Структурная классика',
  3: 'Нежная романтика',
  4: 'Итальянская женственность',
  5: 'Природная непринуждённость',
  6: 'Бохо 70s',
  7: 'Спортивный шик',
  8: 'Gorpcore / Outdoor',
  9: 'Streetwear',
  10: 'Rock Feminine',
  11: 'Готическая романтика',
  12: 'Y2K Feminine',
  13: 'Футуризм',
  14: 'Креативный максимализм',
}

const ANIMALS: Record<string, string> = {
  koshka: 'кошка',
  lisa: 'лиса',
  rys: 'рысь',
  kosulya: 'косуля',
  loshad: 'лошадь',
  voron: 'ворон',
  sokol: 'сокол',
  pantera: 'пантера',
  lebed: 'лебедь',
  vydra: 'выдра',
  lev: 'лев',
  delfin: 'дельфин',
}

const PLANTS: Record<string, string> = {
  anemone: 'анемон',
  poppy: 'мак',
  iris: 'ирис',
  camellia: 'камелия',
  ranunculus: 'ранункулюс',
  magnolia: 'магнолия',
  protea: 'протея',
  dahlia: 'георгин',
  clematis: 'клематис',
  hellebore: 'тёмный морозник',
}

const SPACES: Record<string, string> = {
  forest: 'лес',
  water: 'вода',
  mountains: 'горы',
  open: 'открытое пространство',
  city: 'город',
  home: 'дом и интерьер',
}

const FIXED: Record<string, string> = {
  intro: 'Интро',
  apply: 'Заявка',
  details: 'Одежда: детали',
  places: 'Места: выбор',
  colors: 'Цвет: любимые',
  compare: 'Цвет: сравнения у лица',
  photo: 'Фото',
  'animals-grid': 'Животные: выбор',
  'animals-why': 'Животные: что узнаёт',
  'plants-grid': 'Растения: выбор',
  final: 'Финал',
  submit: 'Отправка',
}

/**
 * Имя экрана из события лендинга по-человечески: `style-3` → «Направление 3. Нежная романтика»,
 * `S5` → «Самоощущение, вопрос 5», `place-forest` → «Место: лес». Незнакомое (в том числе экраны
 * анкет прошлых версий) возвращается как пришло.
 */
export function screenLabel(screen: string): string {
  const id = screen.trim()
  if (FIXED[id]) return FIXED[id]
  let m = /^style-(\d+)$/.exec(id)
  if (m) {
    const n = Number(m[1])
    return DIRECTIONS[n] ? `Направление ${n}. ${DIRECTIONS[n]}` : `Направление ${n}`
  }
  m = /^S([1-7])$/.exec(id)
  if (m) return `Самоощущение, вопрос ${m[1]}`
  m = /^place-(.+)$/.exec(id)
  if (m) return `Место: ${SPACES[m[1]] ?? m[1]}`
  m = /^animal-(.+)$/.exec(id)
  if (m) return `Животное: ${ANIMALS[m[1]] ?? m[1]}`
  m = /^plant-(.+)$/.exec(id)
  if (m) return `Растение: ${PLANTS[m[1]] ?? m[1]}`
  return screen
}

/** 45 → «45 с», 80 → «1 мин 20 с», 600 → «10 мин». */
export function fmtSeconds(sec: number): string {
  const s = Math.max(0, Math.round(sec))
  if (s < 60) return `${s}${NBSP}с`
  const m = Math.floor(s / 60)
  const rest = s % 60
  return rest ? `${m}${NBSP}мин ${rest}${NBSP}с` : `${m}${NBSP}мин`
}

/** Подсказка к метке «капча не грузилась»: где именно виджет не поднялся. */
export function captchaWhere(onCreate: boolean, onSubmit: boolean): string | null {
  if (onCreate && onSubmit) return 'Капча не загрузилась ни на заявке, ни на отправке: анкета прошла ослабленную проверку'
  if (onCreate) return 'Капча не загрузилась на заявке: анкета прошла ослабленную проверку'
  if (onSubmit) return 'Капча не загрузилась на отправке: анкета прошла ослабленную проверку'
  return null
}
