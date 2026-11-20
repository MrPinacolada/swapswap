/**
 * Вкладка «Стиль»: мудборд, стиль-профиль, звёзды, фоновая примерка (SWAP 2.0, волна 3,
 * `14-wave3-spec.md`). Зеркало `backend/app/schemas/style.py` и `schemas/tryon_saved.py` —
 * источник правды там; при смене контракта правим обе стороны.
 */
import type { ShopProductCard } from './shop';

export interface StyleChip {
  key: string;
  label: string;
  /** `attr` — узнаём надёжно; `stem` — по названию, «стараюсь не предлагать». */
  detect: 'attr' | 'stem';
}

export interface StylePaletteColor {
  hex: string;
  name: string;
}

/** «Что учитываю в образах» (10г). Пустое — строка не показывается. Даты рождения нет никогда. */
export interface StyleExplain {
  palette: StylePaletteColor[];
  words: string[];
  sign: string | null;
  avoid: StyleChip[];
  saved: number;
  hidden: number;
  own_items: number;
  size: string | null;
  has_photo: boolean;
  city: string | null;
  /** Волна 4, 7.5: «Из разговоров с Нитью» — сказанное о вкусе, свежее первым. */
  nit: StyleNitPref[];
  /** Волна 4, 7.3: что ещё знает подбор и видит Нить; пустая строка не приходит. */
  taste: StyleTasteRow[];
}

export interface StyleNitPref {
  axis: string;
  value: string;
  polarity: 'like' | 'dislike';
  /** «не предлагаю: каблуки», «люблю: зелёный». */
  label: string;
}

export type StyleTasteKey = 'likes' | 'skips' | 'today' | 'shelf' | 'tryons' | 'outs';

export interface StyleTasteRow {
  key: StyleTasteKey;
  title: string;
  words: string[];
}

// ── Коллаж мудборда (волна 5, `21-wave5-spec.md`) ──────────────────────────────────────────────

/** `try` — «Ещё три направления» (текст 2 теста 4) после готовой тройки. */
export type CollageTrigger = 'first' | 'rebuild' | 'meh' | 'refine' | 'try';
export type CollageReason =
  | 'colors'
  | 'mood'
  | 'common'
  | 'not_me'
  | 'other'
  | 'plant'
  | 'place'
  | 'phrase'
  | 'boards'
  | 'face'
  | 'no_face';
export type CollageStatus = 'queued' | 'building' | 'done' | 'failed';
/** `deferred` — сервис у потолка, бесплатная ждёт: «нарисую через пару часов». */
export type CollageStep = 'prompt' | 'plan' | 'draw' | 'check' | 'deferred';

/** Одна сборка коллажа. Зеркало `StyleCollageRead`. */
export interface StyleCollage {
  build_id: number;
  status: CollageStatus;
  step: CollageStep | null;
  /** Готовый коллаж — подписанная ссылка (живёт минуты: перечитываем состояние, а не храним). */
  image_url: string | null;
  width: number | null;
  height: number | null;
  /** Рисовали с её фото (согласие `mood_face`). */
  face: boolean;
  /** Согласие было, но фото не ушло: `child` / `many` / `none` / `refused` / `no_photo`. */
  face_skip: string | null;
  ai: boolean;
  /** Ответы поменялись после сборки — «Нарисовать заново?». */
  stale: boolean;
  has_prev: boolean;
  /** v4: тройка мудбордов по порядку (пусто у прежних коллажей). */
  boards: MoodBoard[];
  /** v4: вердикт по каждому её фото — `ok` / `not_alone` / `minor` / `no_face` / `no_figure` / `unclear`. */
  photos: Partial<Record<Mood4Slot, string>>;
  /** `unavailable`, `timeout`, `quality`, `busy`, `enqueue`, … — экран M12. */
  error: string | null;
  gen_left: number | null;
  /** ISO: когда откроется новое окно пересборок (только когда их 0). */
  gen_next_at: string | null;
}

/** `GET /style/collage`. `face_consent: null` — ещё не решала (экран M10⁰). */
export interface StyleCollageState {
  collage: StyleCollage | null;
  face_consent: boolean | null;
  has_body_photo: boolean;
  gen_left: number | null;
  gen_next_at: string | null;
  /** Последняя неудачная сборка: M11 её не показывает, а M10 узнаёт причину своего сбоя. */
  last_failed?: { build_id: number; error: string | null } | null;
}

export interface StyleCollageIn {
  /** Ключ повтора: тот же — та же сборка, без второй генерации. */
  req_id: string;
  trigger: CollageTrigger;
  reason?: CollageReason | null;
}

export interface StyleShare {
  /** Подписанная ссылка на картинку 1080×1920, живёт 10 минут. */
  url: string;
  expires_in: number;
  /** На картинке её лицо — показываем предупреждение. */
  face: boolean;
}

export type MoodReportReason = 'not_me' | 'indecent' | 'someone_else' | 'other';

// ── Звёзды ────────────────────────────────────────────────────────────────────────────────────

export interface StarsItem {
  id: number;
  image: string;
  own: boolean;
}

export interface StarsMissing {
  caption: string;
  product: ShopProductCard;
}

export interface StarsCard {
  sign: string;
  glyph: string;
  name: string;
  /** «Скорпиона» — «Покажу, что в ней от Скорпиона» (Z2а). */
  name_gen: string;
  /** «С 23 октября по 21 ноября» — даты знака, не её. */
  dates: string;
  /** «Венера в Весах»; `null` — без года или выбор на границе не сделан. */
  venus: string | null;
  archetype: string;
  venus_line: string | null;
  palette: string[];
  palette_words: string;
  items: StarsItem[];
  /** Z2а — в Шкафу нет вещей вовсе; Z2б — есть, под знак ничего (`items` пуст). */
  wardrobe_empty: boolean;
  missing: StarsMissing | null;
  can_tryon: boolean;
  /** Волна 4, шаг 8: только в Z2б — её вещь «ближе всего, но не совсем»; иначе `null`. */
  closest: StarsItem | null;
}

export interface VenusChoice {
  sign: string;
  /** «Венера в Весах». */
  title: string;
  /** «Пропорции и красивые ткани: атлас, кружево, клёш». */
  text: string;
}

/** `GET /stars/preview`: расчёт без сохранения. */
export interface StarsPreview {
  sun_sign: string;
  venus_sign: string | null;
  venus_candidates: string[] | null;
  /** «в Весах»; на границе — `null`. */
  venus_prep: string | null;
  boundary_lead: string | null;
  boundary: VenusChoice[] | null;
}

// ── Фоновая примерка одной вещи (шаг 5) ───────────────────────────────────────────────────────

export type TryonSurface = 'feed' | 'stars' | 'product' | 'look_card';
export type TryonFunding = 'free' | 'budget' | 'd55';
export type TryonSavedState =
  | 'queued'
  | 'rendering'
  | 'ready'
  | 'partial'
  | 'failed'
  | 'consent_missing';

export interface TryonSavedIn {
  /** Ключ идемпотентности: повтор отдаёт текущее состояние и ничего не списывает. */
  req_id: string;
  target: { product_id: number } | { wardrobe_item_id: number };
  surface: TryonSurface;
}

export interface TryonSaved {
  look_id: number;
  state: TryonSavedState;
  funding: TryonFunding | null;
  counter: { left: number; total: number } | null;
  poll_after_ms: number;
  result_url: string | null;
  /** Готовую уже показали в ленте — вставка не повторяется. */
  seen: boolean;
  product_id: number | null;
  wardrobe_item_id: number | null;
  /** «Примеряю пальто на тебе»: категория в винительном. */
  word: string | null;
  /** «в юбке», «с сумкой» — подпись готовой «ты в юбке SELA»; нет слова в словаре — null. */
  on_you?: string | null;
  /** «ты в пальто SELA». */
  store: string | null;
  /** Та же вещь на той же фигуре уже примерена или примеряется (26.10): без списания и без нового
   *  образа. */
  reused?: boolean;
}

// ── Анкета «Твой мудборд» v4 (тест 4) ────────────────────────────────────────────────────────
// Зеркало `StyleV4*` в `backend/app/schemas/style.py` — менять парой.

/** Мудборд тройки: название и строка — из замысла, картинка — когда готов. */
export interface MoodBoard {
  n: number;
  status: 'pending' | 'done' | 'failed';
  title: string | null;
  line: string | null;
  image_url: string | null;
  width: number | null;
  height: number | null;
}

export type Mood4Slot = 'face1' | 'face2' | 'body';
export type Mood4React = 'yes' | 'try' | 'mood' | 'part' | 'no';
export type Mood4Mark = 'yes' | 'no';

export interface Mood4Style {
  id: string;
  /** Из 14 ядровых: показываются первыми. */
  core: boolean;
  name: string;
  words: string[];
  pal: string[];
  /** Картинка «четыре образа» ~1000×520. */
  img: string;
}

export interface Mood4Question {
  id: string;
  text: string;
  /** 1 — один ответ, 2 — до двух. */
  max: number;
  options: string[];
}

export interface Mood4Catalog {
  react: { key: Mood4React; label: string }[];
  styles: Mood4Style[];
  questions: Mood4Question[];
  lengths: string[];
  heel: string[];
  metal: string[];
  colors: { name: string; hex: string }[];
}

export interface Mood4Limits {
  skirt: string[];
  dress: string[];
  heel: string[];
  metal: string[];
  cwant: string[];
  cno: string[];
  noOwn: string;
  height: number | null;
}

export interface Mood4Answers {
  order: string[];
  r: Record<string, Mood4React>;
  tok: Record<string, Record<string, Mood4Mark>>;
  q: Record<string, string[]>;
  open: string;
  lim: Mood4Limits;
}

/** `GET /style/v4`. */
export interface Mood4State {
  catalog: Mood4Catalog;
  answers: Mood4Answers;
  next_style: string | null;
  styles_done: boolean;
  rev: number;
  /** Её фото для мудбордов — подписанные ссылки на 10 минут. */
  photos: Partial<Record<Mood4Slot, string>>;
}

/** `PUT /style/v4/answers`: только изменённое; `null` снимает ответ или отметку. */
export interface Mood4Patch {
  order?: string[];
  r?: Record<string, Mood4React | null>;
  tok?: Record<string, Record<string, Mood4Mark | null>>;
  q?: Record<string, string[]>;
  open?: string;
  lim?: Partial<Mood4Limits>;
}
