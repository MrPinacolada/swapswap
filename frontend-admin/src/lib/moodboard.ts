import type { MoodboardMark, MoodboardPhotoKind, MoodboardStatus } from '../api/moodboard'
import { NBSP } from './format'

// «Твой мудборд»: русские подписи для CRM. Тексты из docs/research/mood-2026-10-10:
// направления, драпинг и вопросы из runbook-v2.2.md (разделы 3, 4.1, 4.2), слаги и имена
// животных, растений и среды из contract.md (совпадают с bridge.py). Незнакомое значение
// печатается как есть: бэк и лендинг пишутся параллельно, страница не должна падать на новом слаге.

/** Прочерк в пустой ячейке. Короткое тире: длинное в текстах CRM не используем. */
export const DASH = '–'

export const STATUS: Record<MoodboardStatus, { label: string; cls: string }> = {
  DRAFT: { label: 'Черновик', cls: 'grey' },
  SUBMITTED: { label: 'Отправлена', cls: 'green' },
}
export function statusOf(s: string): { label: string; cls: string } {
  return STATUS[s as MoodboardStatus] ?? { label: s, cls: 'grey' }
}

/** Шаги анкеты, `step` = максимум достигнутого (contract.md). */
export const STEPS: Record<number, string> = {
  1: 'заявка',
  2: 'направления',
  3: 'фото и рост',
  4: 'драпинг',
  5: 'животные',
  6: 'растения',
  7: 'вопросы',
  8: 'среда',
}
export const STEP_COUNT = 8

export const MARK: Record<MoodboardMark, { label: string; cls: string }> = {
  love: { label: 'Нравится', cls: 'green' },
  meh: { label: 'Нейтрально', cls: 'grey' },
  no: { label: 'Не моё', cls: 'rose' },
}
export function markOf(m: string): { label: string; cls: string } {
  return MARK[m as MoodboardMark] ?? { label: m, cls: 'grey' }
}

export const ASPIRATION: Record<string, string> = {
  me: 'это я',
  wish: 'хотела бы',
}

// ── Фото ──────────────────────────────────────────────────────────────────────────────────────

export const PHOTO_SLOTS: { kind: MoodboardPhotoKind; label: string; required: boolean }[] = [
  { kind: 'front', label: 'Лицо', required: true },
  { kind: 'profile', label: 'Профиль', required: true },
  { kind: 'full', label: 'В полный рост', required: true },
  { kind: 'fav1', label: 'Любимое 1', required: false },
  { kind: 'fav2', label: 'Любимое 2', required: false },
]

// ── 3. Драпинг ────────────────────────────────────────────────────────────────────────────────

const DRAPING_UNKNOWN = 'не знаю, нет такой вещи под рукой'

export const DRAPING: { key: 'q1' | 'q2' | 'q3' | 'q4'; text: string; options: Record<string, string> }[] = [
  {
    key: 'q1',
    text: 'Серебро или золото у лица выглядит чище?',
    options: { silver: 'серебро', gold: 'золото', unknown: DRAPING_UNKNOWN },
  },
  {
    key: 'q2',
    text: 'Чёрный вплотную к лицу освежает или гасит?',
    options: { fresh: 'освежает', dull: 'гасит', unknown: DRAPING_UNKNOWN },
  },
  {
    key: 'q3',
    text: 'Пыльная роза или шалфей у лица: гармонирует или делает уставшей?',
    options: { fits: 'гармонирует', tired: 'делает уставшей', unknown: DRAPING_UNKNOWN },
  },
  {
    key: 'q4',
    text: 'Яркий чистый цвет, фуксия или электрик: оживляет или забивает?',
    options: { lively: 'оживляет', kills: 'забивает', unknown: DRAPING_UNKNOWN },
  },
]

// ── 4.1. Направления ──────────────────────────────────────────────────────────────────────────

/** Паспорта владельца 01–14 (14.10): `n` = номер паспорта = порядок показа. */
export const DIRECTIONS: { n: number; name: string; desc: string }[] = [
  {
    n: 1,
    name: 'Холодный минимализм',
    desc: 'Эстетика чистых линий, сдержанной элегантности и ясной конструкции. Качество и пропорции важнее декора',
  },
  {
    n: 2,
    name: 'Структурная классика',
    desc: 'Современная интерпретация классического гардероба: выразительный крой, элегантность без демонстративности, интеллектуальная собранность',
  },
  {
    n: 3,
    name: 'Нежная романтика',
    desc: 'Светлая романтическая эстетика: мягкость, деликатные фактуры, плавные линии и маленькие женственные детали без драматичности',
  },
  {
    n: 4,
    name: 'Итальянская женственность',
    desc: 'Выразительная, уверенная женственность с подчёркнутой фигурой, тёплой телесностью и ощущением красивой жизни',
  },
  {
    n: 5,
    name: 'Природная непринуждённость',
    desc: 'Естественное движение, свободные силуэты, натуральные фактуры и непринуждённая простота',
  },
  {
    n: 6,
    name: 'Бохо 70s',
    desc: 'Артистичная эстетика 1970-х: ретросилуэты, винтажная палитра, декоративные фактуры, многослойность',
  },
  {
    n: 7,
    name: 'Спортивный шик',
    desc: 'Спортивная динамика и комфорт вместе с городской элегантностью; не тренировочная форма',
  },
  {
    n: 8,
    name: 'Gorpcore / Outdoor',
    desc: 'Техническая функциональность, защитные слои и практичность outdoor-одежды, адаптированной для города',
  },
  {
    n: 9,
    name: 'Streetwear',
    desc: 'Городское самовыражение через игру пропорций, многослойность, графику и неожиданные сочетания',
  },
  {
    n: 10,
    name: 'Rock Feminine',
    desc: 'Женственность с рок-характером: чувственные силуэты против грубых фактур, экокожа, сатин, серебристая фурнитура',
  },
  {
    n: 11,
    name: 'Готическая романтика',
    desc: 'Утончённая тёмная романтика: исторические мотивы, вытянутые силуэты, бархат и кружево',
  },
  {
    n: 12,
    name: 'Y2K Feminine',
    desc: 'Игривая женственность рубежа 1990-х и 2000-х: компактные силуэты, глянец, миниатюрные аксессуары',
  },
  {
    n: 13,
    name: 'Футуризм',
    desc: 'Эксперимент с формой, технологичными фактурами и необычной геометрией',
  },
  {
    n: 14,
    name: 'Креативный максимализм',
    desc: 'Осознанное смешение цветов, принтов, фактур, масштабов и аксессуаров при понятной композиционной логике',
  },
]
export function directionName(n: number): string {
  return DIRECTIONS.find((d) => d.n === n)?.name ?? `Направление ${n}`
}

// ── 4.2. Семь вопросов ────────────────────────────────────────────────────────────────────────

/** Буквы кириллицей, как в `bridge.POLE_OF`; порядок показа в CRM исходный, не перемешанный. */
export const LETTERS = ['а', 'б', 'в', 'г', 'д'] as const

export const QUESTIONS: { n: number; text: string; multi: boolean; options: Record<string, string> }[] = [
  {
    n: 1,
    text: 'Когда ты чувствуешь себя наиболее собой, тебе ближе',
    multi: true,
    options: {
      а: 'живая, открытая, лёгкая',
      б: 'сексуальная и уверенная',
      в: 'спокойная и собранная',
      г: 'нежная и мягкая',
      д: 'свободная и немного дикая',
    },
  },
  {
    n: 2,
    text: 'Когда ты хочешь произвести впечатление, тебе приятнее выглядеть как',
    multi: true,
    options: {
      а: 'очень красивая и женственная',
      б: 'яркая и запоминающаяся',
      в: 'сексуальная, но без очевидной демонстративности',
      г: 'необычная и интересная',
      д: 'спокойная, дорогая, собранная',
    },
  },
  {
    n: 3,
    text: 'Что тебе важнее в одежде в обычной жизни',
    multi: true,
    options: {
      а: 'удобно и легко двигаться',
      б: 'подчёркивает фигуру',
      в: 'красиво даже без усилий',
      г: 'что-то необычное',
      д: 'одежда не отвлекает от жизни',
    },
  },
  {
    n: 4,
    text: 'Одно главное ощущение от своего образа',
    multi: false,
    options: { а: 'свежесть', б: 'чувственность', в: 'лёгкость', г: 'уверенность', д: 'нежность' },
  },
  {
    n: 5,
    text: 'Что ближе по энергии',
    multi: false,
    options: {
      а: 'солнечная и тёплая',
      б: 'прохладная и спокойная',
      в: 'живая и искристая',
      г: 'глубокая и магнетичная',
      д: 'мягкая и обволакивающая',
    },
  },
  {
    n: 6,
    text: 'Что ближе в женственности',
    multi: false,
    options: { а: 'мягкость', б: 'сексуальность', в: 'игривость', г: 'элегантность', д: 'естественность' },
  },
  {
    n: 7,
    text: 'Чего точно не хочешь в образе',
    multi: true,
    options: {
      а: 'слишком милой',
      б: 'слишком строгой',
      в: 'слишком сексуальной',
      г: 'слишком правильно и скучно',
      д: 'слишком эксцентрично',
    },
  },
]

/** Буквы ответа в исходном порядке а…д; незнакомые в конце, как пришли. */
export function sortLetters(letters: string[]): string[] {
  const idx = (l: string): number => {
    const i = (LETTERS as readonly string[]).indexOf(l)
    return i < 0 ? LETTERS.length : i
  }
  return [...letters].sort((a, b) => idx(a) - idx(b))
}

// ── 4.3. Животные ─────────────────────────────────────────────────────────────────────────────

export const ANIMALS: Record<string, string> = {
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
export function animalName(slug: string): string {
  return ANIMALS[slug] ?? slug
}

export const CAT_TYPES: Record<string, string> = {
  abyssinian: 'стройная и гладкая (абиссинский тип)',
  somali: 'стройная и пушистая (сомалийский)',
  british: 'округлая и плотная (британский)',
  oriental: 'вытянутая и графичная (ориентальный)',
  mainecoon: 'крупная и фактурная (мейн-кун)',
  mixed: 'смешанный тип',
}

/** Уточнение животного: у кошки слаг типа или свой текст, у остальных свой текст. */
export function animalType(slug: string, type: string | null): { text: string; own: boolean } | null {
  if (!type) return null
  if (slug === 'koshka' && CAT_TYPES[type]) return { text: CAT_TYPES[type], own: false }
  return { text: type, own: true }
}

export const ANIMAL_FEATURES: Record<string, string> = {
  lines: 'линии тела и головы',
  proportions: 'пропорции и масштаб',
  gaze: 'взгляд',
  pose: 'поза и манера держаться',
  motion: 'плавность / резкость движения',
  surface: 'шерсть, перья, поверхность',
  silhouette: 'силуэт в пространстве',
  other: 'другое',
}

// ── 4.3. Растения ─────────────────────────────────────────────────────────────────────────────

/** Порядок ранбука и `bridge.ANKETA_PLANTS`; порядок показа человеку свой, в `metaphor_order`. */
export const PLANTS: Record<string, string> = {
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
export function plantName(slug: string): string {
  return PLANTS[slug] ?? slug
}

// ── 4.4. Среда ────────────────────────────────────────────────────────────────────────────────

export const SPACES: Record<string, { label: string; varieties: Record<string, string> }> = {
  forest: {
    label: 'лес',
    varieties: { coniferous: 'хвойный', deciduous: 'лиственный', tropical: 'тропический', mixed: 'смешанный' },
  },
  water: {
    label: 'вода',
    varieties: { lake: 'озеро', river: 'река', sea: 'море', ocean: 'океан' },
  },
  mountains: {
    label: 'горы',
    varieties: { rocky: 'скалистые', forested: 'лесистые', snowy: 'снежные', volcanic: 'вулканические' },
  },
  open: {
    label: 'простор',
    varieties: { meadow: 'луг', steppe: 'степь', savanna: 'саванна', desert: 'пустыня' },
  },
  city: {
    label: 'город',
    varieties: {
      modern: 'современный',
      historic: 'исторический',
      gothic: 'готический',
      industrial: 'индустриальный',
      lowrise: 'малоэтажный',
    },
  },
  home: {
    label: 'дом',
    varieties: { modern: 'современный', classic: 'классический', country: 'загородный', eclectic: 'эклектичный' },
  },
}
export function spaceName(space: string): string {
  return SPACES[space]?.label ?? space
}
export function varietyName(space: string, variety: string | null): string {
  if (!variety) return 'разновидность не выбрана'
  return SPACES[space]?.varieties[variety] ?? variety
}

export const ATMOSPHERES: Record<string, string> = {
  soft_sunny: 'мягкая и солнечная',
  cool_foggy: 'прохладная и туманная',
  dark_mysterious: 'тёмная и загадочная',
  bright_dynamic: 'яркая и динамичная',
  quiet_contemplative: 'тихая и созерцательная',
}

// ── Воронка по экранам ────────────────────────────────────────────────────────────────────────

const SCREEN_STEP: Record<string, string> = {
  intro: 'Интро',
  application: 'Заявка',
  apply: 'Заявка',
  contacts: 'Заявка',
  dir: 'Направления',
  direction: 'Направления',
  directions: 'Направления',
  photo: 'Фото и рост',
  photos: 'Фото и рост',
  height: 'Рост',
  drape: 'Драпинг',
  draping: 'Драпинг',
  animal: 'Животные',
  animals: 'Животные',
  plant: 'Растения',
  plants: 'Растения',
  q: 'Вопросы',
  question: 'Вопросы',
  questions: 'Вопросы',
  env: 'Среда',
  submit: 'Отправка',
  review: 'Отправка',
  done: 'Спасибо',
  thanks: 'Спасибо',
  resume: 'Возврат',
}
const ENV_SCREEN: Record<string, string> = {
  space: 'пространство',
  spaces: 'пространство',
  variety: 'разновидность',
  atmosphere: 'атмосфера',
  atmo: 'атмосфера',
}

/**
 * Имя экрана из события лендинга по-человечески: `dir-3` → «Направление 3. Нежная романтика»,
 * `q-5` → «Вопрос 5», `animal-lisa` → «Животные: лиса». Имена закреплены «Дополнением 10.10»
 * контракта; незнакомое возвращается как пришло.
 */
export function screenLabel(screen: string): string {
  const m = /^([a-z]+)(?:[-_:.](.+))?$/i.exec(screen.trim())
  if (!m) return screen
  const head = (m[1] ?? '').toLowerCase()
  const tail = m[2] ?? ''
  const step = SCREEN_STEP[head]
  if (!step) return screen
  if (!tail) return step
  const n = Number(tail)
  const isNum = Number.isInteger(n) && n > 0
  if (step === 'Направления' && isNum) return `Направление ${n}. ${directionName(n)}`
  if (step === 'Вопросы' && isNum) return `Вопрос ${n}`
  if (step === 'Драпинг' && isNum) return `Драпинг, вопрос ${n}`
  if (step === 'Животные' && tail === 'grid') return 'Животные: выбор'
  if (step === 'Животные' && tail === 'why') return 'Животные: что узнаёт'
  if (step === 'Животные' && ANIMALS[tail]) return `Животные: ${ANIMALS[tail]}`
  if (step === 'Растения' && tail.endsWith('-asp') && PLANTS[tail.slice(0, -4)])
    return `Растение: ${PLANTS[tail.slice(0, -4)]}, это ты или хотела бы`
  if (step === 'Растения' && PLANTS[tail]) return `Растение: ${PLANTS[tail]}`
  if (step === 'Среда' && ENV_SCREEN[tail]) return `Среда: ${ENV_SCREEN[tail]}`
  if (step === 'Среда' && SPACES[tail]) return `Среда: разновидность, ${SPACES[tail].label.toLowerCase()}`
  if (step === 'Фото и рост') {
    const slot = PHOTO_SLOTS.find((s) => s.kind === tail)
    if (slot) return `Фото: ${slot.label.toLowerCase()}`
  }
  return `${step} · ${tail}`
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
