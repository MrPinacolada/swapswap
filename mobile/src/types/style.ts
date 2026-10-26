/**
 * Вкладка «Стиль»: мудборд, стиль-профиль, звёзды, фоновая примерка (SWAP 2.0, волна 3,
 * `14-wave3-spec.md`). Зеркало `backend/app/schemas/style.py` и `schemas/tryon_saved.py` —
 * источник правды там; при смене контракта правим обе стороны.
 */
import type { ShopProductCard } from './shop';

export type BoardVerdict = 'like' | 'no' | 'unsure';
export type BoardStatus = 'me' | 'want' | 'pretty';
/** `not_me` (волна 5) — «Не похожа на себя»: только когда коллаж рисовали с её фото. */
export type MehReason = 'colors' | 'mood' | 'common' | 'items' | 'not_me' | 'other';
export type StyleStage = 'empty' | 'partial' | 'built';

export interface StyleRefineIn {
  plant?: string | null;
  place?: string[] | null;
  /** M9 «Своя фраза» (волна 5): до 60 знаков, без контактов и ссылок. */
  phrase?: string | null;
}

/** Раздел ответов приходит целиком; доски и статусы сервер сливает по ключу доски. */
export interface StyleAnswersIn {
  boards?: Record<string, BoardVerdict>;
  status?: Record<string, BoardStatus>;
  words?: string[];
  avoid?: string[];
  colors?: string[];
  animal?: string | null;
  refine?: StyleRefineIn;
  reaction?: 'like' | 'meh' | null;
  meh?: MehReason[];
  words_override?: Partial<Record<'1' | '2' | '3', string>>;
}

export interface StyleBoard {
  n: number;
  title: string;
  /** Путь на бэке `/style/img/<имя>?v=<хэш>` — картинка навсегда в кэше. */
  img: string;
  /** Первые три цвета паспорта — полоска «Пока вижу …» (M1). */
  palette?: StylePaletteColor[];
}

export interface StyleOption {
  key: string;
  label: string;
  img?: string | null;
  hex?: string | null;
}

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

export interface StyleProfile {
  words: string[];
  palette: StylePaletteColor[];
  avoid: StyleChip[];
  reaction: 'like' | 'meh' | null;
  /** Плитки слота коллажа до волны 5: её понравившиеся доски. */
  boards: StyleBoard[];
  /** M11б «Вместо …»: варианты для каждого из трёх слов. */
  alternatives?: Partial<Record<'1' | '2' | '3', string[]>>;
}

export interface StyleAnswers {
  boards?: Record<string, BoardVerdict>;
  status?: Record<string, BoardStatus>;
  words?: string[];
  avoid?: string[];
  colors?: string[];
  animal?: string | null;
  refine?: StyleRefineIn;
  reaction?: 'like' | 'meh' | null;
  meh?: MehReason[];
  words_override?: Partial<Record<'1' | '2' | '3', string>>;
}

export interface StyleState {
  stage: StyleStage;
  seen: number;
  total: number;
  deck: StyleBoard[];
  refine_deck: StyleBoard[];
  words: StyleOption[];
  avoid: StyleChip[];
  colors: StyleOption[];
  prefill_colors: string[];
  animals: StyleOption[];
  plants: StyleOption[];
  places: StyleOption[];
  answers: StyleAnswers;
  rev: number;
  profile: StyleProfile | null;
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

export interface StyleShopRow {
  items: ShopProductCard[];
}

// ── Коллаж мудборда (волна 5, `21-wave5-spec.md`) ──────────────────────────────────────────────

export type CollageTrigger = 'first' | 'rebuild' | 'meh' | 'refine';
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
export type CollageStep = 'prompt' | 'draw' | 'check';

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
