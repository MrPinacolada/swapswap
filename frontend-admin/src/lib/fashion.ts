import type {
  FashionAxis,
  FashionCountry,
  FashionSignals,
  FashionSourceKey,
  FashionSourceStatus,
  TrendClass,
  TrendOverride,
} from '../api/fashion'

// §17.6: человеческие подписи для страницы «Мода». Значения осей — закрытые словари
// нейромодерации (backend/app/services/moderation.py: _COLORS_PRIMARY, _PRINTS, _FITS, _LENGTHS,
// _SILHOUETTES, _MATERIAL_LOOKS, _STYLE_TAGS). Незнакомое значение печатается как есть.

export const AXES: FashionAxis[] = ['color', 'print', 'fit', 'silhouette', 'length', 'material_look', 'style']

export const AXIS_LABEL: Record<FashionAxis, string> = {
  color: 'цвет',
  print: 'принт',
  fit: 'посадка',
  silhouette: 'силуэт',
  length: 'длина',
  material_look: 'материал',
  style: 'стиль',
}

export const AXIS_VALUES: Record<FashionAxis, Record<string, string>> = {
  color: {
    BLACK: 'чёрный',
    WHITE: 'белый',
    GREY: 'серый',
    BEIGE: 'бежевый',
    BROWN: 'коричневый',
    RED: 'красный',
    PINK: 'розовый',
    ORANGE: 'оранжевый',
    YELLOW: 'жёлтый',
    GREEN: 'зелёный',
    BLUE: 'синий',
    LIGHT_BLUE: 'голубой',
    PURPLE: 'фиолетовый',
    DENIM: 'джинсовый',
    METALLIC: 'металлик',
    MULTI: 'разноцветный',
  },
  print: {
    SOLID: 'однотонный',
    STRIPES: 'полоска',
    CHECK: 'клетка',
    FLORAL: 'цветы',
    POLKA_DOT: 'горох',
    ANIMAL: 'анималистичный',
    GRAPHIC: 'надпись или рисунок',
    ABSTRACT: 'абстракция',
  },
  fit: {
    SLIM: 'приталенная',
    REGULAR: 'прямая',
    LOOSE: 'свободная',
    OVERSIZE: 'оверсайз',
  },
  silhouette: {
    SKINNY: 'скинни',
    STRAIGHT: 'прямой',
    WIDE: 'широкий',
    FLARE: 'клёш',
    MOM: 'мом',
    A_LINE: 'трапеция',
    PENCIL: 'карандаш',
    PUFFY: 'пышный',
  },
  length: {
    CROPPED: 'укороченная',
    SHORT: 'короткая',
    MIDI: 'миди',
    LONG: 'длинная',
    MAXI: 'макси',
  },
  material_look: {
    DENIM: 'деним',
    KNIT: 'трикотаж',
    LEATHER: 'кожа',
    SUEDE: 'замша',
    FUR: 'мех',
    LACE: 'кружево',
    SATIN: 'атлас',
    QUILTED: 'стёганый',
    PLAIN: 'обычная ткань',
  },
  style: {
    CASUAL: 'кэжуал',
    CLASSIC: 'классика',
    SPORTY: 'спорт',
    ROMANTIC: 'романтичный',
    MINIMAL: 'минимализм',
    BOLD: 'смелый',
  },
}

export function axisLabel(axis: string): string {
  return AXIS_LABEL[axis as FashionAxis] ?? axis
}

/** Подпись значения оси; регистр не важен (бэк может отдать `midi` или `MIDI`). */
export function valueLabel(axis: string, value: string): string {
  const dict = AXIS_VALUES[axis as FashionAxis]
  return dict?.[value.toUpperCase()] ?? value
}

export const CLASS_META: Record<TrendClass, { arrow: string; label: string; cls: string }> = {
  up: { arrow: '↑', label: 'растёт', cls: 'up' },
  flat: { arrow: '→', label: 'держится', cls: 'flat' },
  down: { arrow: '↓', label: 'падает', cls: 'down' },
}

export const SIGNAL_COLUMNS: { key: keyof FashionSignals; label: string; title: string }[] = [
  { key: 'ru', label: 'РФ', title: 'Wordstat, вся Россия' },
  { key: 'msk', label: 'Москва', title: 'Wordstat, Москва' },
  { key: 'spb', label: 'Питер', title: 'Wordstat, Санкт-Петербург' },
  { key: 'kzn', label: 'Казань', title: 'Wordstat, Казань' },
  { key: 'global', label: 'Европа', title: 'Google Trends через DataForSEO: GB, DE, FR, IT, ES' },
  { key: 'audience', label: 'Аудитория', title: 'Доля сердечек у вещей с этим значением' },
  { key: 'supply', label: 'Новинки', title: 'Доля значения среди новых товаров каталога' },
]

export const OVERRIDE_OPTIONS: { mode: TrendOverride; label: string }[] = [
  { mode: null, label: 'Авто' },
  { mode: 'off', label: 'Не брать' },
  { mode: 'on', label: 'Всегда' },
]

export const SOURCE_LABEL: Record<FashionSourceKey, { name: string; what: string }> = {
  wordstat: { name: 'Wordstat', what: 'Поиск Яндекса: Россия, Москва, Питер, Казань' },
  dataforseo: { name: 'DataForSEO', what: 'Google Trends по пяти странам Европы' },
  audience: { name: 'Аудитория', what: 'Сердечки и пропуски в ленте Shop' },
  supply: { name: 'Новинки', what: 'Что магазины завезли за 30 дней' },
}

export const SOURCE_STATUS: Record<FashionSourceStatus, { label: string; cls: string }> = {
  ok: { label: 'ок', cls: 'green' },
  error: { label: 'ошибка', cls: 'danger' },
  no_key: { label: 'нет ключа', cls: 'warn' },
  disabled: { label: 'выключен', cls: 'grey' },
  pending: { label: 'ждёт сбора', cls: 'grey' },
  running: { label: 'идёт сбор', cls: 'warn' },
}

export const COUNTRIES: { code: FashionCountry; label: string }[] = [
  { code: 'GB', label: 'Великобритания' },
  { code: 'DE', label: 'Германия' },
  { code: 'FR', label: 'Франция' },
  { code: 'IT', label: 'Италия' },
  { code: 'ES', label: 'Испания' },
]

/** «2026-W41» → «41-я неделя 2026». */
export function fmtIsoWeek(week: string): string {
  const m = /^(\d{4})-W(\d{1,2})$/.exec(week)
  return m ? `${Number(m[2])}-я неделя ${m[1]}` : week
}

/** Автор правки: имя или id учётки. */
export function fmtAuthor(v: string | number | null | undefined): string {
  if (v == null || v === '') return 'неизвестно кто'
  return typeof v === 'number' ? `учётка #${v}` : v
}
