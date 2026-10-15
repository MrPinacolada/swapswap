/**
 * «Твой мудборд» (/mood), анкета v2.4: ВСЕ тексты и коды вариантов в одном месте.
 *
 * Источники (docs/research/mood-2026-10-10/v2-4/):
 *  - вопросы и варианты дословно из анкеты редактора v2.4 (`source/anketa_v2_4_spec.md`);
 *  - описания растений и подсказки уточнения животных — прежние (ранбук 4.3);
 *  - коды вариантов строго по бэку (`backend/app/services/moodboard_vocab.py`): бэк проверяет их
 *    закрытыми схемами, лишний или переименованный код здесь означает 422 у всех сразу. Подписи
 *    тоже совпадают с бэком буква в букву (их сверяет тест бэка): из них собирается пакет для
 *    ChatGPT;
 *  - интерфейсные строки (кнопки, подсказки, ошибки) наши: женский род, «ты».
 *
 * Правила копирайта лендинга: без длинного тире, без «сосед», «рядом», «в твоём районе»,
 * «матч», «обмен». Любой вопрос анкеты можно пропустить (v2.4, правило 1).
 */
import { MERCHANT } from '../merchant'

export interface Opt {
  value: string
  label: string
  sub?: string
}

// ── шаги ─────────────────────────────────────────────────────────────────────────────────────

/** Восемь шагов анкеты v2.4, номера = `step` контракта (максимум достигнутого). */
export const STEPS = [
  { n: 1, title: 'Знакомство' },
  { n: 2, title: 'Одежда' },
  { n: 3, title: 'Самоощущение' },
  { n: 4, title: 'Места' },
  { n: 5, title: 'Цвет' },
  { n: 6, title: 'Фото' },
  { n: 7, title: 'Животные' },
  { n: 8, title: 'Растения' },
] as const

export const STEPS_TOTAL = STEPS.length

export function stepTitle(n: number): string {
  return STEPS.find((s) => s.n === n)?.title ?? ''
}

// ── интро, возврат, финал ────────────────────────────────────────────────────────────────────

// `⁠` (word joiner) вокруг тире в диапазонах: на 360 px «3–5» рвалось на «3–» и «5 дней».
export const INTRO = {
  title: 'Твой мудборд',
  kicker: 'Твоя эстетика без готовых ярлыков',
  lead:
    'Выбери образы, цвета, места и детали, в которых узнаёшь себя. Мы соберём по ним твой ' +
    'мудборд и пришлём в Telegram через 3⁠–⁠5 дней.',
  facts: [
    {
      h: 'Можно пропускать',
      t: 'Любой вопрос необязательный. Пропуск не значит «не моё», просто ответа нет.',
    },
    {
      h: '«Это я» и «нравится»',
      t: 'Это разные ответы: нравиться может и то, что не про тебя.',
    },
    {
      h: 'Фото по желанию',
      t: 'Если захочешь, вставим твой портрет в мудборд как есть, без перерисовки лица.',
    },
  ],
  swap: 'Мудборд собирает команда SWAP, приложения для выбора одежды свайпом.',
  start: 'Начать',
  closedTitle: 'Набор закрыт',
  closedText: 'Сейчас анкеты не принимаем. Следующий набор откроем позже.',
}

/** Слова-обрывки для коллажа на интро и финале. Декор, скринридеру не читается. */
export const COLLAGE_WORDS = [
  'лиса',
  'шалфей',
  'кашемир',
  'туман',
  'серебро',
  'ирис',
  'старый город',
  'бархат',
]

export const RESUME = {
  title: 'С возвращением!',
  text: (n: number, title: string) => `Ты остановилась на шаге ${n}, «${title}». Продолжим?`,
  action: 'Продолжить',
}

export const LOST = {
  title: 'Черновик не нашёлся',
  text:
    'Так бывает, если анкету не открывали больше трёх дней или в браузере почистили данные сайта. ' +
    'Начнём заново?',
  action: 'Начать заново',
}

export const LOAD_ERROR = {
  title: 'Не получилось загрузить',
  text: 'Проверь интернет и попробуй ещё раз.',
  action: 'Попробовать ещё раз',
}

export const THANKS = {
  title: 'Спасибо! Анкета у нас.',
  text: 'Напишу тебе в Telegram.',
  appTitle: 'Пока ждёшь: SWAP в приложении',
  appText: 'Листай одежду магазинов свайпом и собирай образы из своих вещей.',
  appLink: 'Открыть SWAP',
  /** Полная навигация, а не RouterLink: метки ловит captureUtm() в main.ts на загрузке. */
  appHref: '/get?utm_source=moodboard&utm_medium=referral&utm_campaign=moodboard_thanks',
}

export const SAVE_STRIP = 'Не сохранилось, пробую ещё'

export const NAV = {
  back: 'Назад',
  next: 'Дальше',
  skip: 'Пропустить',
  loading: 'Загружаем…',
}

/** Подсказки под вопросом: сколько можно выбрать. */
export const PICK_HINT = {
  one: 'Выбери один вариант или пропусти.',
  upTo: (n: number) => `До ${n}. Можно пропустить.`,
  any: 'Сколько угодно. Можно пропустить.',
  limit: (n: number) => `Уже ${n}. Чтобы выбрать другое, сними одно.`,
}

// ── заявка (шаг 1) ───────────────────────────────────────────────────────────────────────────

/**
 * Адрес для отзыва согласия. Спека §1: e-mail вписывает владелец; до его решения стоит общий
 * адрес поддержки из реквизитов (lib/merchant.ts), чтобы в тексте не висел плейсхолдер.
 */
export const CONSENT_REVOKE_EMAIL = MERCHANT.email

export const APPLY = {
  title: 'Как с тобой связаться',
  lead: 'Напишем в Telegram, когда мудборд будет готов. Почта нужна на случай, если в нике опечатка.',
  telegram: { label: 'Ник в Telegram', placeholder: '@username' },
  email: { label: 'E-mail', placeholder: 'you@mail.ru' },
  name: { label: 'Как к тебе обращаться', placeholder: 'Мария' },
  /** Текст юр-гейта (спека §4) со сроком владельца. Ссылки дописывает компонент. */
  consent:
    // Дословно юр-гейт (спека §4), падеж «кому» руками: в MERCHANT имя в именительном.
    'Мне исполнилось 18 лет. Даю согласие ИП Хабировой Р. Р. ' +
    'на обработку моих фото, роста, имени, Telegram, e-mail и ответов анкеты для подбора стиля и ' +
    'связи со мной. Фото и контакты хранятся в РФ и удаляются через 30 дней после отправки ' +
    `анкеты. Согласие можно отозвать письмом на ${CONSENT_REVOKE_EMAIL}, данные удалят в течение ` +
    '10 рабочих дней.',
  consentMore: 'Подробнее:',
  consentDoc: 'Согласие',
  privacyDoc: 'Политика',
  consentNote: 'Фото нужны только для подбора, их никто не публикует и не оценивает.',
  captchaNote: 'Форму проверяет SmartCaptcha от Яндекса, чтобы отличить человека от робота.',
  captchaBroken: 'Проверка на робота сейчас не грузится. Ничего, отправляй так.',
  submit: 'Дальше',
  busy: 'Отправляем…',
  errors: {
    telegram: 'Ник из 5⁠–⁠32 символов: латиница, цифры и _',
    email: 'Похоже, в адресе опечатка',
    name: 'Имя от 2 до 40 символов',
    consent: 'Отметь согласие, без него мы не можем принять анкету',
    captcha: 'Проверка не прошла. Пройди её ещё раз и нажми «Дальше»',
    rate: 'Слишком часто. Попробуй чуть позже.',
    invalid: 'Что-то не так с ником или почтой. Проверь и попробуй ещё раз.',
    network: 'Не получилось отправить. Проверь интернет и попробуй ещё раз.',
  },
}

// ── шаг 2: направления одежды ────────────────────────────────────────────────────────────────

export interface Direction {
  n: number
  title: string
  desc: string
}

/**
 * Паспорта владельца 01–14 (`passports-14-styles.pdf`, 14.10): `n` = номер паспорта = порядок
 * показа, описание — вводная фраза паспорта.
 */
export const DIRECTIONS: Direction[] = [
  { n: 1, title: 'Холодный минимализм', desc: 'Эстетика чистых линий, сдержанной элегантности и ясной конструкции. Качество и пропорции важнее декора; современный городской образ строится на точности формы и спокойной палитре.' },
  { n: 2, title: 'Структурная классика', desc: 'Современная интерпретация классического гардероба: выразительный крой, элегантность без демонстративности, интеллектуальная собранность и вещи с ощущением мастерства.' },
  { n: 3, title: 'Нежная романтика', desc: 'Светлая романтическая эстетика, основанная на мягкости, деликатных фактурах, плавных линиях и маленьких женственных деталях без драматичности.' },
  { n: 4, title: 'Итальянская женственность', desc: 'Выразительная, уверенная женственность с подчёркнутой фигурой, тёплой телесностью и ощущением красивой жизни. Современная городская одежда важнее буквальных итальянских символов.' },
  { n: 5, title: 'Природная непринуждённость', desc: 'Красота естественного движения, свободных силуэтов, натуральных фактур и непринуждённой простоты. Не требует идеальной собранности или демонстрации статуса.' },
  { n: 6, title: 'Бохо 70s', desc: 'Артистичная эстетика 1970-х: ретросилуэты, винтажная палитра, декоративные фактуры, многослойность и неочевидные сочетания с характером.' },
  { n: 7, title: 'Спортивный шик', desc: 'Спортивная динамика и комфорт, соединённые с современной городской элегантностью. Не тренировочная форма, а стиль на стыке спортивных и неспортивных вещей.' },
  { n: 8, title: 'Gorpcore / Outdoor', desc: 'Техническая функциональность, защитные слои и конструктивная практичность outdoor-одежды, адаптированной для города.' },
  { n: 9, title: 'Streetwear', desc: 'Свободное городское самовыражение через игру пропорций, многослойность, графику и неожиданные сочетания, связанные с современной уличной культурой.' },
  { n: 10, title: 'Rock Feminine', desc: 'Выразительная женственность с рок-характером: чувственные силуэты в контрасте с грубыми фактурами, экокожей, сатином и серебристой фурнитурой.' },
  { n: 11, title: 'Готическая романтика', desc: 'Утончённая тёмная романтика: исторические мотивы, вытянутые силуэты, бархат и кружево создают атмосферу тайны, глубины и поэтичной драматичности.' },
  { n: 12, title: 'Y2K Feminine', desc: 'Игривая женственность рубежа 1990-х и 2000-х: компактные силуэты, глянец, миниатюрные аксессуары и лёгкая дерзость в современной интерпретации.' },
  { n: 13, title: 'Футуризм', desc: 'Эксперимент с формой, технологичными фактурами и необычной геометрией. Одежда становится способом исследовать новые пропорции и представления о красоте.' },
  { n: 14, title: 'Креативный максимализм', desc: 'Самовыражение через осознанное смешение цветов, принтов, фактур, масштабов и аксессуаров. Максимум визуальной индивидуальности при понятной композиционной логике.' },
]

/** Доска направления: одна вертикальная картинка владельца (12.10), 2:3. */
export const boardSrc = (n: number) => `/mood-img/board-${n}.webp`

/** Пропорция доски до загрузки: заглушка того же роста, чтобы вопросы не прыгали. */
export const BOARD_RATIO = '2 / 3'

export const BOARD = {
  zoom: 'Увеличить',
  close: 'Закрыть',
  zoomLabel: (title: string) => `Мудборд «${title}» крупно`,
  alt: (d: Direction) => `Мудборд «${d.title}». ${d.desc}`,
  failed: 'Доска не загрузилась. Ответить можно и по описанию.',
  retry: 'Повторить',
}

export type Reaction = 'self_style' | 'aspirational_style' | 'aesthetic_like' | 'not_for_me' | 'unknown'

export const REACTIONS: { value: Reaction; label: string; sub: string }[] = [
  { value: 'self_style', label: 'Это мой стиль', sub: 'узнаю себя в такой одежде, даже если ношу её нечасто' },
  { value: 'aspirational_style', label: 'Хочу попробовать на себе', sub: 'пока не мой гардероб, но хочется примерить' },
  { value: 'aesthetic_like', label: 'Красиво, но не для меня', sub: 'нравится как идея, носить не хочется' },
  { value: 'not_for_me', label: 'Не моё', sub: 'понравившиеся детали можно отметить ниже' },
  { value: 'unknown', label: 'Пока не знаю', sub: '' },
]

/** Реакции, после которых спрашиваем «когда так одеваться». */
export const REACTIONS_WITH_OCCASIONS: Reaction[] = ['self_style', 'aspirational_style']

export const OCCASIONS: Opt[] = [
  { value: 'everyday', label: 'Каждый день' },
  { value: 'work', label: 'На работе или учёбе' },
  { value: 'evening', label: 'Вечером' },
  { value: 'event', label: 'На события' },
  { value: 'travel', label: 'В поездках' },
  { value: 'later', label: 'Хочу попробовать позже' },
  { value: 'other', label: 'Другое' },
]

export const WEARING: Opt[] = [
  { value: 'already', label: 'Уже ношу так' },
  { value: 'sometimes', label: 'Иногда ношу' },
  { value: 'rarely', label: 'Пока почти не ношу' },
]

export const STYLE_TEXT = {
  reaction: 'Как тебе это направление?',
  occasions: 'Когда тебе хотелось бы так одеваться?',
  occasionsHint: 'Можно несколько. Можно пропустить.',
  occasionOther: 'Когда ещё',
  wearing: 'Ты уже так одеваешься?',
  wearingHint: 'Чтобы не путать твой стиль и то, что сейчас в шкафу. Необязательно.',
  liked: 'Что тебе здесь нравится?',
  likedHint: 'Фасон, цвет, ткань, вещь, аксессуар, сочетание, настроение',
  disliked: 'Что тебе здесь не нравится или не подходит?',
  dislikedHint: 'Форма, длина, декор, материал, цвет, образ',
  textsLead: 'Оба поля необязательные, даже если всё «не моё».',
}

/** Мини-блок деталей после 14 досок: измерение → подпись и варианты. */
export const DETAILS: { key: 'form' | 'texture' | 'decor'; label: string; options: Opt[] }[] = [
  {
    key: 'form',
    label: 'Форма',
    options: [
      { value: 'soft', label: 'Плавные и мягкие линии' },
      { value: 'structured', label: 'Структурные и геометричные' },
      { value: 'both', label: 'Оба' },
      { value: 'none', label: 'Ни один' },
    ],
  },
  {
    key: 'texture',
    label: 'Фактура',
    options: [
      { value: 'smooth', label: 'Гладкие поверхности' },
      { value: 'relief', label: 'Выраженная фактура и рельеф' },
      { value: 'both', label: 'Оба' },
      { value: 'none', label: 'Ни один' },
    ],
  },
  {
    key: 'decor',
    label: 'Детали',
    options: [
      { value: 'laconic', label: 'Лаконичность' },
      { value: 'decorative', label: 'Выразительный декор' },
      { value: 'both', label: 'Оба' },
      { value: 'none', label: 'Ни один' },
    ],
  },
]

export const DETAILS_TEXT = {
  title: 'Какие детали тебе приятнее видеть в образах?',
  lead: 'Можно выбрать оба варианта или ни один. Это про одежду, а не про тебя.',
}

// ── шаг 3: самоощущение S1–S7 ────────────────────────────────────────────────────────────────

export type SelfKey = 'S1' | 'S2' | 'S3' | 'S4' | 'S5' | 'S6' | 'S7'

export interface SelfQuestion {
  key: SelfKey
  text: string
  /** null — сколько угодно. */
  max: number | null
  options: Opt[]
  /** Варианты, которые исключают остальные («Затрудняюсь», «Ничего из перечисленного»). */
  exclusive: string[]
  ownPlaceholder: string
}

export const SELF: SelfQuestion[] = [
  {
    key: 'S1',
    text: 'Какие слова больше всего подходят тебе самой?',
    max: 3,
    options: [
      { value: 'lively', label: 'Живая' },
      { value: 'calm', label: 'Спокойная' },
      { value: 'tender', label: 'Нежная' },
      { value: 'confident', label: 'Уверенная' },
      { value: 'free', label: 'Свободная' },
      { value: 'sensual', label: 'Чувственная' },
      { value: 'playful', label: 'Игривая' },
      { value: 'restrained', label: 'Сдержанная' },
      { value: 'bold', label: 'Смелая' },
      { value: 'thoughtful', label: 'Задумчивая' },
      { value: 'own', label: 'Свой вариант' },
      { value: 'unsure', label: 'Затрудняюсь' },
    ],
    exclusive: ['unsure'],
    ownPlaceholder: 'Твоё слово',
  },
  {
    key: 'S2',
    text: 'Какое впечатление тебе иногда хочется производить своим образом?',
    max: 2,
    options: [
      { value: 'elegant', label: 'Элегантное' },
      { value: 'bright', label: 'Яркое' },
      { value: 'sensual', label: 'Чувственное' },
      { value: 'tender', label: 'Нежное' },
      { value: 'unusual', label: 'Необычное' },
      { value: 'restrained', label: 'Сдержанное' },
      { value: 'bold', label: 'Смелое' },
      { value: 'none', label: 'Никакого определённого' },
      { value: 'own', label: 'Своё' },
    ],
    exclusive: ['none'],
    ownPlaceholder: 'Какое',
  },
  {
    key: 'S3',
    text: 'Что важнее всего в одежде на каждый день?',
    max: 3,
    options: [
      { value: 'movement', label: 'Удобство движения' },
      { value: 'fabrics', label: 'Приятные ткани' },
      { value: 'care', label: 'Простота ухода' },
      { value: 'effortless', label: 'Красиво без долгих сборов' },
      { value: 'figure', label: 'Возможность подчеркнуть фигуру' },
      { value: 'combine', label: 'Легко комбинировать' },
      { value: 'detail', label: 'Интересная деталь' },
      { value: 'dresscode', label: 'Соответствие дресс-коду' },
      { value: 'own', label: 'Другое' },
    ],
    exclusive: [],
    ownPlaceholder: 'Что ещё',
  },
  {
    key: 'S4',
    text: 'Как тебе хочется чувствовать себя в любимом повседневном образе?',
    max: 2,
    options: [
      { value: 'free', label: 'Свободно' },
      { value: 'cozy', label: 'Уютно' },
      { value: 'collected', label: 'Собранно' },
      { value: 'energetic', label: 'Энергично' },
      { value: 'calm', label: 'Спокойно' },
      { value: 'sensual', label: 'Чувственно' },
      { value: 'playful', label: 'Игриво' },
      { value: 'confident', label: 'Уверенно' },
      { value: 'own', label: 'Свой вариант' },
      { value: 'unknown', label: 'Пока не знаю' },
    ],
    exclusive: ['unknown'],
    ownPlaceholder: 'Как',
  },
  {
    key: 'S5',
    text: 'Насколько заметными тебе хочется делать образы чаще всего?',
    max: 1,
    options: [
      { value: 'restrained', label: 'Сдержанными' },
      { value: 'one_accent', label: 'Лаконичными с одним акцентом' },
      { value: 'expressive', label: 'Выразительными и заметными' },
      { value: 'mood', label: 'По-разному в зависимости от настроения' },
      { value: 'unknown', label: 'Не знаю' },
    ],
    exclusive: [],
    ownPlaceholder: '',
  },
  {
    key: 'S6',
    text: 'Если тебе близко понятие женственности в образе, через что хочется её выражать?',
    max: 2,
    options: [
      { value: 'soft_lines', label: 'Мягкие линии' },
      { value: 'sensual', label: 'Чувственные силуэты' },
      { value: 'playful', label: 'Игривые детали' },
      { value: 'elegant', label: 'Элегантный крой' },
      { value: 'natural', label: 'Естественность' },
      { value: 'varies', label: 'По-разному' },
      { value: 'not_define', label: 'Не хочу определять свой стиль через женственность' },
      { value: 'own', label: 'Своё' },
    ],
    exclusive: ['not_define'],
    ownPlaceholder: 'Через что',
  },
  {
    key: 'S7',
    text: 'Какого впечатления от своего образа тебе точно не хочется?',
    max: null,
    options: [
      { value: 'doll', label: 'Слишком кукольного' },
      { value: 'official', label: 'Слишком официального' },
      { value: 'revealing', label: 'Слишком откровенного' },
      { value: 'predictable', label: 'Слишком предсказуемого' },
      { value: 'theatrical', label: 'Слишком театрального' },
      { value: 'sporty', label: 'Слишком спортивного' },
      { value: 'nothing', label: 'Ничего из перечисленного' },
      { value: 'own', label: 'Свой вариант' },
    ],
    exclusive: ['nothing'],
    ownPlaceholder: 'Какого',
  },
]

export const S2_WHERE: Opt[] = [
  { value: 'work', label: 'Работа' },
  { value: 'evening', label: 'Вечер' },
  { value: 'meeting', label: 'Встреча' },
  { value: 'event', label: 'Событие' },
  { value: 'other', label: 'Другое' },
]

export const SELF_TEXT = {
  lead: 'Слова про тебя, а не научная оценка. Можно пропустить любой вопрос.',
  s2Where: 'Где именно? По желанию.',
  s6Note: 'Вопрос можно пропустить целиком.',
  s7TooMuch: 'Что для тебя уже слишком? Например, какая деталь или в какой ситуации',
  s7Placeholder: 'Необязательно',
  ownLabel: 'Свой вариант',
}

// ── шаг 4: места ─────────────────────────────────────────────────────────────────────────────

export type SpaceSlug = 'forest' | 'water' | 'mountains' | 'open' | 'city' | 'home'

export interface Space {
  slug: SpaceSlug
  label: string
  sub: string
  varietyTitle: string
  varieties: Opt[]
}

export const SPACES: Space[] = [
  {
    slug: 'forest',
    label: 'Лес',
    sub: 'природа, глубина, укрытие',
    varietyTitle: 'Какой лес?',
    varieties: [
      { value: 'coniferous', label: 'Хвойный' },
      { value: 'deciduous', label: 'Лиственный' },
      { value: 'tropical', label: 'Тропический' },
      { value: 'mixed', label: 'Смешанный' },
    ],
  },
  {
    slug: 'water',
    label: 'Вода',
    sub: 'течение, горизонт, движение',
    varietyTitle: 'Какая вода?',
    varieties: [
      { value: 'lake', label: 'Озеро' },
      { value: 'river', label: 'Река' },
      { value: 'sea', label: 'Море' },
      { value: 'ocean', label: 'Океан' },
    ],
  },
  {
    slug: 'mountains',
    label: 'Горы',
    sub: 'рельеф, высота, масштаб',
    varietyTitle: 'Какие горы?',
    varieties: [
      { value: 'rocky', label: 'Скалистые' },
      { value: 'forested', label: 'Лесистые' },
      { value: 'snowy', label: 'Снежные' },
      { value: 'volcanic', label: 'Вулканические' },
    ],
  },
  {
    slug: 'open',
    label: 'Открытое пространство',
    sub: 'воздух, простор, даль',
    varietyTitle: 'Какой простор?',
    varieties: [
      { value: 'meadow', label: 'Луг' },
      { value: 'steppe', label: 'Степь' },
      { value: 'savanna', label: 'Саванна' },
      { value: 'desert', label: 'Пустыня' },
    ],
  },
  {
    slug: 'city',
    label: 'Город',
    sub: 'ритм, улицы, структура',
    varietyTitle: 'Какой город?',
    varieties: [
      { value: 'modern', label: 'Современный' },
      { value: 'historic', label: 'Исторический' },
      { value: 'gothic', label: 'Готический' },
      { value: 'industrial', label: 'Индустриальный' },
      { value: 'lowrise', label: 'Малоэтажный' },
    ],
  },
  {
    slug: 'home',
    label: 'Дом и интерьер',
    sub: 'личное пространство, уют',
    varietyTitle: 'Какой дом?',
    varieties: [
      { value: 'modern', label: 'Современный' },
      { value: 'classic', label: 'Классический' },
      { value: 'country', label: 'Загородный' },
      { value: 'eclectic', label: 'Эклектичный' },
    ],
  },
]

export function spaceBySlug(slug: string): Space | undefined {
  return SPACES.find((s) => s.slug === slug)
}

export const RELEVANCE_PLACE: Opt[] = [
  { value: 'self', label: 'Это про меня' },
  { value: 'like', label: 'Просто нравится' },
]

export const ATMOSPHERES: Opt[] = [
  { value: 'soft_sunny', label: 'Мягкая солнечная' },
  { value: 'cool_foggy', label: 'Прохладная туманная' },
  { value: 'dark_mysterious', label: 'Тёмная загадочная' },
  { value: 'bright_dynamic', label: 'Яркая динамичная' },
  { value: 'quiet_contemplative', label: 'Тихая созерцательная' },
  { value: 'own', label: 'Своя' },
  { value: 'unknown', label: 'Не знаю' },
]

export const PLACE_MAIN: Opt[] = [
  { value: 'light', label: 'Свет' },
  { value: 'air', label: 'Воздух' },
  { value: 'water', label: 'Вода' },
  { value: 'architecture', label: 'Архитектура' },
  { value: 'silence', label: 'Тишина' },
  { value: 'movement', label: 'Движение' },
  { value: 'materials', label: 'Материалы' },
  { value: 'other', label: 'Другое' },
]

export const PLACES_TEXT = {
  title: 'В каких пространствах ты узнаёшь себя?',
  lead:
    'Представь места, которые отражают тебя, а не просто подходят для отпуска. Выбери одно или ' +
    'два главных. Можно не выбирать ничего.',
  limit: 'Уже два места. Чтобы выбрать другое, сними одно.',
  own: 'Своё',
  ownPlaceholder: 'Опиши своими словами',
  relevance: 'Это место про тебя?',
  atmosphere: 'Какое здесь освещение и настроение?',
  atmosphereOwn: 'Опиши своими словами',
  main: 'Что здесь главное для тебя?',
  mainHint: 'Можно несколько. Необязательно.',
  mainOther: 'Что ещё',
}

// ── шаг 5: цвет ──────────────────────────────────────────────────────────────────────────────

/** Любимые оттенки: коды и образцы как на бэке (`moodboard_vocab.COLORS`). */
export const COLORS: { value: string; label: string; hex: string }[] = [
  { value: 'white', label: 'Белый', hex: '#F7F6F2' },
  { value: 'milk', label: 'Молочный', hex: '#EFE6D8' },
  { value: 'beige', label: 'Бежевый', hex: '#D9C3A5' },
  { value: 'camel', label: 'Кемел', hex: '#B58A60' },
  { value: 'brown', label: 'Коричневый', hex: '#6B4A35' },
  { value: 'black', label: 'Чёрный', hex: '#151515' },
  { value: 'grey', label: 'Серый', hex: '#9A9A9A' },
  { value: 'graphite', label: 'Графитовый', hex: '#4A4D52' },
  { value: 'powder', label: 'Пудровый', hex: '#E7C6C3' },
  { value: 'pink', label: 'Розовый', hex: '#E79AB4' },
  { value: 'fuchsia', label: 'Фуксия', hex: '#C2187A' },
  { value: 'red', label: 'Красный', hex: '#C0262D' },
  { value: 'burgundy', label: 'Бордовый', hex: '#6E1F2E' },
  { value: 'terracotta', label: 'Терракотовый', hex: '#B5603F' },
  { value: 'orange', label: 'Оранжевый', hex: '#E8762B' },
  { value: 'mustard', label: 'Горчичный', hex: '#C9A227' },
  { value: 'yellow', label: 'Жёлтый', hex: '#F2D04B' },
  { value: 'olive', label: 'Оливковый', hex: '#6F7442' },
  { value: 'green', label: 'Зелёный', hex: '#2F7D4F' },
  { value: 'sage', label: 'Шалфей', hex: '#A8B59A' },
  { value: 'light_blue', label: 'Голубой', hex: '#A8CBE6' },
  { value: 'blue', label: 'Синий', hex: '#2F5BB7' },
  { value: 'navy', label: 'Тёмно-синий', hex: '#1E2A4A' },
  { value: 'lavender', label: 'Лавандовый', hex: '#B8A6D9' },
  { value: 'purple', label: 'Фиолетовый', hex: '#6B3F8E' },
  { value: 'silver', label: 'Серебристый', hex: '#C4C8CD' },
  { value: 'gold', label: 'Золотистый', hex: '#C9A54E' },
]
export const FAVORITE_COLORS_MAX = 3

export const COLORS_TEXT = {
  title: 'Какие цвета ты любишь?',
  lead: 'Выбери до трёх любимых оттенков в одежде и образах или напиши свой. Можно пропустить.',
  limit: 'Уже три. Чтобы выбрать другой, сними один.',
  ownLabel: 'Свой оттенок',
  ownPlaceholder: 'Например, графит с синевой',
  ownAdd: 'Добавить',
  avoid: 'Есть цвет, которого ты не хочешь в своих образах?',
  avoidPlaceholder: 'Необязательно',
  selectedLabel: (n: number) => `Выбрано: ${n} из 3`,
}

/** Быстрые сравнения у лица (модуль внешности v2.3): левый и правый оттенок. Иллюстрации, не тест. */
export const COMPARISONS: { id: string; left: string; right: string; leftHex: string; rightHex: string }[] = [
  { id: 'QP-ORANGE', left: 'Яркий тёплый оранжевый', right: 'Холодная насыщенная фуксия', leftHex: '#E8642A', rightHex: '#C2187A' },
  { id: 'QP-CHROMA', left: 'Яркий кобальтовый', right: 'Приглушённый серо-синий', leftHex: '#1F4FC7', rightHex: '#6B7A90' },
  { id: 'QP-VALUE', left: 'Светло-синий', right: 'Глубокий синий', leftHex: '#9DBBE3', rightHex: '#1F2F5E' },
]

export const COMPARISON_ANSWERS: Opt[] = [
  { value: 'left', label: 'Левый' },
  { value: 'right', label: 'Правый' },
  { value: 'both', label: 'Оба' },
  { value: 'neither', label: 'Ни один' },
  { value: 'not_possible', label: 'Нет подходящих тканей' },
]

export const CONFIDENCE: Opt[] = [
  { value: 'sure', label: 'Уверена' },
  { value: 'unsure', label: 'Сомневаюсь' },
]

/** Бытовые наблюдения у лица. Варианты выбраны в спеке v2.4 §2 (у редактора их нет). */
export const OBSERVATIONS: { key: 'black' | 'white' | 'metal'; question: string; options: Opt[] }[] = [
  {
    key: 'black',
    question: 'Чёрный у лица',
    options: [
      { value: 'fresh', label: 'Освежает' },
      { value: 'dull', label: 'Гасит' },
      { value: 'unknown', label: 'Не знаю' },
    ],
  },
  {
    key: 'white',
    question: 'Белый или кремовый у лица',
    options: [
      { value: 'fresh', label: 'Освежает' },
      { value: 'dull', label: 'Гасит' },
      { value: 'unknown', label: 'Не знаю' },
    ],
  },
  {
    key: 'metal',
    question: 'Какой металл у лица смотрится лучше?',
    options: [
      { value: 'silver', label: 'Серебро' },
      { value: 'gold', label: 'Золото' },
      { value: 'both', label: 'Оба' },
      { value: 'unknown', label: 'Не знаю' },
    ],
  },
]

export const COMPARE_TEXT = {
  title: 'Хочешь попробовать пару сравнений возле лица?',
  lead:
    'Если есть подходящие ткани, приложи их по очереди к лицу в одинаковом рассеянном дневном ' +
    'свете. Если нет, спокойно пропусти: мудборд всё равно будет.',
  note: 'Картинки ниже показывают оттенки. Это не тест на цветотип.',
  where: 'Где тебе больше нравится лицо?',
  noticed: 'Что заметила у лица?',
  noticedPlaceholder: 'Тени, контраст, цвет лица, ничего',
  confidence: 'Насколько уверена?',
  leftName: 'Левый',
  rightName: 'Правый',
  obsTitle: 'Ещё пара наблюдений',
  obsLead: 'Если знаешь по опыту. Можно пропустить.',
}

// ── шаг 6: фото ──────────────────────────────────────────────────────────────────────────────

export type PhotoKind = 'front' | 'second'

export interface PhotoSlot {
  kind: PhotoKind
  title: string
  line: string
  /** Есть пара картинок-примеров `public/mood-img/photo-{kind}-{good|bad}.jpg`. */
  examples: boolean
}

export const PHOTO_SLOTS: PhotoSlot[] = [
  {
    kind: 'front',
    title: 'Портрет анфас',
    line: 'Без фильтра, камера на уровне глаз, рассеянный дневной свет. Без макроселфи вплотную.',
    examples: true,
  },
  {
    kind: 'second',
    title: 'Второй портрет или вполоборота',
    line: 'По желанию: похожий портрет или ракурс ¾.',
    examples: false,
  },
]

export const PHOTO_TEXT = {
  title: 'Добавим твой портрет?',
  lead:
    'Если хочешь, мы вставим твоё настоящее фото в мудборд без перерисовки лица. Без фото анкета ' +
    'и мудборд всё равно получатся.',
  good: 'Так хорошо',
  bad: 'Так не подойдёт',
  optional: 'по желанию',
  previewAlt: (title: string) => `Твоё фото: ${title.toLowerCase()}`,
  exampleAlt: (title: string, good: boolean) =>
    `Пример: ${title.toLowerCase()}, ${good ? 'так хорошо' : 'так не подойдёт'}`,
  add: 'Добавить фото',
  addHint: 'Снять сейчас или выбрать из галереи',
  replace: 'Заменить',
  remove: 'Удалить',
  uploaded: 'Загружено',
  preparing: 'Готовим фото…',
  uploading: 'Загружаем…',
  permission: 'Разрешаю использовать исходное фото в финальном мудборде',
  permissionNote: 'Без этой галки фото в мудборд не попадёт, даже если загружено.',
  privacy: 'Фото видим только мы, их никто не оценивает, через 30 дней после отправки они удаляются.',
  errors: {
    decode: 'Не получилось открыть фото. Попробуй другое.',
    invalid: 'Это не похоже на фото. Подойдёт JPEG или PNG.',
    tooLarge: 'Файл слишком большой, попробуй другое фото.',
    limit: 'Больше фото не поместится. Удали одно и загрузи снова.',
    // Часовой лимит фото на анкету (30): повтор через пару секунд не поможет.
    rate: 'Слишком много загрузок подряд. Подожди немного и попробуй снова.',
    network: 'Не загрузилось. Проверь интернет и попробуй ещё раз.',
    retry: 'Попробовать ещё раз',
  },
}

// ── шаг 7: животные ──────────────────────────────────────────────────────────────────────────

export interface Animal {
  slug: string
  name: string
  /** Заголовок уточнения: род у животных разный. */
  refineTitle: string
  /** Подсказка уточнения, ранбук 4.3 (таблица редактора). У кошки вместо неё типы. */
  hint: string
}

export const ANIMALS: Animal[] = [
  { slug: 'koshka', name: 'Кошка', refineTitle: 'Какая кошка?', hint: '' },
  { slug: 'lisa', name: 'Лиса', refineTitle: 'Какая именно лиса?', hint: 'рыжая, песец, корсак; силуэт и оттенок шерсти' },
  { slug: 'rys', name: 'Рысь', refineTitle: 'Какая именно рысь?', hint: 'вид, кисточки, силуэт, пятнистость' },
  { slug: 'kosulya', name: 'Косуля', refineTitle: 'Какая именно косуля?', hint: 'летний / зимний окрас, ракурс' },
  { slug: 'loshad', name: 'Лошадь', refineTitle: 'Какая именно лошадь?', hint: 'верховая, арабская, тяжеловоз, пони; масть и движения' },
  { slug: 'voron', name: 'Ворон', refineTitle: 'Какой именно ворон?', hint: 'силуэт в покое или полёте' },
  { slug: 'sokol', name: 'Сокол', refineTitle: 'Какой именно сокол?', hint: 'сапсан или другой вид; в полёте либо на присаде' },
  { slug: 'pantera', name: 'Пантера', refineTitle: 'Какая именно пантера?', hint: 'чёрный леопард или ягуар; поза и пластика' },
  { slug: 'lebed', name: 'Лебедь', refineTitle: 'Какой именно лебедь?', hint: 'белый либо чёрный, на воде либо в полёте' },
  { slug: 'vydra', name: 'Выдра', refineTitle: 'Какая именно выдра?', hint: 'речная или морская' },
  { slug: 'lev', name: 'Лев', refineTitle: 'Какой именно лев?', hint: 'самец или самка; объём гривы, пропорции, поза' },
  { slug: 'delfin', name: 'Дельфин', refineTitle: 'Какой именно дельфин?', hint: 'вид, изгиб тела, в воде или в прыжке' },
]

export function animalBySlug(slug: string): Animal | undefined {
  return ANIMALS.find((a) => a.slug === slug)
}

/** Типы кошки, ранбук 4.3, коды по контракту. */
export const CAT_TYPES: { value: string; label: string; sub: string }[] = [
  { value: 'abyssinian', label: 'Стройная и гладкая', sub: 'абиссинский тип' },
  { value: 'somali', label: 'Стройная и пушистая', sub: 'сомалийский' },
  { value: 'british', label: 'Округлая и плотная', sub: 'британский' },
  { value: 'oriental', label: 'Вытянутая и графичная', sub: 'ориентальный' },
  { value: 'mainecoon', label: 'Крупная и фактурная', sub: 'мейн-кун' },
  { value: 'mixed', label: 'Смешанный тип', sub: 'беспородная / другая' },
]

/** Признаки, ранбук 4.3, коды по контракту. */
export const ANIMAL_FEATURES: { value: string; label: string }[] = [
  { value: 'lines', label: 'Линии тела и головы' },
  { value: 'proportions', label: 'Пропорции и масштаб' },
  { value: 'gaze', label: 'Взгляд' },
  { value: 'pose', label: 'Поза и манера держаться' },
  { value: 'motion', label: 'Плавность / резкость движения' },
  { value: 'surface', label: 'Шерсть, перья, поверхность' },
  { value: 'silhouette', label: 'Силуэт в пространстве' },
  { value: 'other', label: 'Другое' },
]

export const ANIMALS_TEXT = {
  title: 'Есть животное, в котором ты узнаёшь себя?',
  lead:
    'Отметь, в ком узнаёшь себя, и чей образ хотела бы примерить. До двух в каждой категории, ' +
    'можно никого.',
  hint:
    'Выбирай не самую красивую фотографию, а животное, с которым есть визуальная ассоциация. ' +
    'Если никто не подходит, назови своё внизу.',
  me: 'Это я',
  wish: 'Хочу такой образ',
  count: (me: number, wish: number) => `«Это я»: ${me} из 2 · «Хочу такой образ»: ${wish} из 2`,
  limitMe: 'Уже два «это я». Чтобы отметить другое, сними одну отметку.',
  limitWish: 'Уже два «хочу такой образ». Чтобы отметить другое, сними одну отметку.',
  ownLabel: 'Другое: напиши своё животное',
  ownPlaceholder: 'Например, сова',
  none: 'Никого',
  refineTag: { me: 'Это я', wish: 'Хочу такой образ' },
  refineLead: 'Необязательно, можно пропустить.',
  refineLabel: 'Уточни, если хочется',
  catOwn: 'Другая порода или мой тип',
  catOwnPlaceholder: 'Например, сфинкс',
  reasonTitle: 'Что ты в нём узнаёшь?',
  reasonLead: 'До трёх признаков. Необязательно.',
  reasonOtherPlaceholder: 'Что ещё',
  reasonTextLabel: 'Что именно узнаю в нём: форма, пластика, детали',
  reasonTextPlaceholder: 'Например: длинная шея и спокойный взгляд',
  reasonLimit: 'Уже три признака. Чтобы выбрать другой, сними один.',
}

// ── шаг 8: растения и финал ──────────────────────────────────────────────────────────────────

export interface Plant {
  slug: string
  name: string
  desc: string
}

/** Описания из ранбука. Порядок показа задаёт бэк (`metaphor_order.plants`). */
export const PLANTS: Plant[] = [
  { slug: 'anemone', name: 'Анемон', desc: 'живой, немного дикий, графичный, не слишком сладкий; в тёмной серединке характер и напряжение.' },
  { slug: 'poppy', name: 'Мак', desc: 'живой, яркий, чувственный и немного дерзкий; нежные лепестки, но цвет и форма дают силу.' },
  { slug: 'iris', name: 'Ирис', desc: 'собранный и сильный по форме, но женственный; сложность, немного странности и благородства без сладости.' },
  { slug: 'camellia', name: 'Камелия', desc: 'гладкие лепестки, чистая форма, женственность без хрупкости, спокойная чувственность, немного дорогая и собранная.' },
  { slug: 'ranunculus', name: 'Ранункулюс', desc: 'много мягких лепестков, живой объём, нежность без хрупкости, чувственный и тёплый, но не кукольный.' },
  { slug: 'magnolia', name: 'Магнолия', desc: 'крупная, мягкая, очень женственная, тёплая, но сильная и цельная; не девочковая, а чувственная и уверенная.' },
  { slug: 'protea', name: 'Протея', desc: 'крупная, скульптурная, немного дикая, очень сильная по форме; женственность есть, хрупкости и милоты нет.' },
  { slug: 'dahlia', name: 'Георгин', desc: 'много лепестков, но форма собранная и сильная; красота, плотность, немного драматичности без тяжести.' },
  { slug: 'clematis', name: 'Клематис', desc: 'лёгкий, живой, немного дикий, не сладкий; движение, открытость и характер.' },
  { slug: 'hellebore', name: 'Тёмный морозник', desc: 'спокойный и странный, сдержанный, немного магический, но не сказочный; мягкость, глубина, внутренняя сила.' },
]

export const RELEVANCE_PLANT: Opt[] = [
  { value: 'self', label: 'Это тоже я' },
  { value: 'like', label: 'Просто нравится' },
  { value: 'wish', label: 'Хотела бы быть такой' },
  { value: 'no', label: 'Не моё' },
]

export const PLANT_REFINE: Opt[] = [
  { value: 'form', label: 'Форма' },
  { value: 'shade', label: 'Оттенок' },
  { value: 'petals', label: 'Лепестки и фактура' },
  { value: 'motion', label: 'Движение' },
  { value: 'contrast', label: 'Контраст' },
  { value: 'mood', label: 'Настроение' },
  { value: 'other', label: 'Другое' },
]

export const PLANTS_TEXT = {
  title: 'Какое растение откликается тебе?',
  lead: 'Выбери те, что интересны: их уточним на следующих экранах. Оценивать все не нужно.',
  ownLabel: 'Своё растение',
  ownPlaceholder: 'Например, вереск',
  none: 'Ни одно',
  picked: (n: number) => (n ? `Выбрано: ${n}` : ''),
  relevance: 'Что это для тебя?',
  refine: 'Что именно откликается?',
  refineHint: 'Можно несколько. Необязательно.',
  text: 'Своими словами',
  textPlaceholder: 'Точный оттенок, форма, настроение',
}

export const FINAL_TEXT = {
  title: 'Последнее',
  missing: 'Есть что-то важное в твоей эстетике, чего не было в вопросах?',
  missingHint: 'Место, вещь, материал, символ или ощущение',
  main: 'Если в мудборде должна остаться только одна твоя ассоциация, что это будет?',
  mainHint: 'Самое важное по-твоему. Не обязательно из списков выше',
  placeholder: 'Необязательно',
}

// ── отправка (шаг 9) ─────────────────────────────────────────────────────────────────────────

export const SUBMIT = {
  title: 'Почти всё',
  ready: 'После отправки анкету уже не изменить и не открыть.',
  missingLead: 'Чтобы отправить, не хватает:',
  goTo: 'Вернуться',
  submit: 'Отправить',
  busy: 'Отправляем…',
  // Сюда же попадает 429 на пачке сохранений (tester L6), поэтому без «проверь интернет».
  unsaved: 'Ответы ещё сохраняются. Подожди несколько секунд и нажми «Отправить» ещё раз.',
  errors: {
    captcha: 'Проверка не прошла. Пройди её ещё раз и отправь заново.',
    rate: 'Слишком часто. Попробуй чуть позже.',
    network: 'Не получилось отправить. Проверь интернет и попробуй ещё раз.',
    incomplete: 'Сервер говорит, что чего-то не хватает. Список выше.',
  },
}

/** Подписи пунктов «не хватает», если их назовёт сервер. В v2.4 всё необязательно. */
export const MISSING_LABELS: Record<string, string> = {}

/** «минута» в винительном падеже после «ещё примерно N»: 1 минуту, 3 минуты, 21 минуту. */
export function minutesWord(n: number): string {
  const m10 = n % 10
  const m100 = n % 100
  if (m10 === 1 && m100 !== 11) return 'минуту'
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return 'минуты'
  return 'минут'
}
