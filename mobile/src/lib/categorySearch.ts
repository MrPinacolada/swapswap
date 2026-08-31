/**
 * M-01. Поиск по каталогу категорий (D-44) — русская морфология без библиотек.
 *
 * Чинит внешний баг PrimeTestLab #6245: поиск был подстрочным (`name.includes(query)`), поэтому
 * «платье» не находило «Платья», «куртка» — «Куртки», «сумка» — «Сумки». Единственное число не
 * переживало ни одну категорию, а каталог назван во множественном ЦЕЛИКОМ — то есть не работал
 * ровно тот способ ввода, которым человек называет вещь, которую отдаёт («у меня есть платье»).
 * Хуже: слова-примеры в самом плейсхолдере («платье») и в пустом экране («куртка», «сумка») вели
 * в тупик — приложение подсказывало запросы, которые само же не находило. Поэтому копирайт
 * подсказок теперь живёт ЗДЕСЬ (`searchPlaceholder`/`searchEmptyHint`), рядом с матчингом, и
 * заперт тестом: каждое слово-пример обязано что-то находить в каталоге.
 *
 * Алгоритм — лёгкий стеммер + двусторонний префиксный матч стеммов:
 *   1) нормализация: lowercase, ё→е, разрез по не-буквам, однобуквенные токены выбрасываются
 *      (это «и» из «Шарфы и платки» — оно матчит пол-каталога и не значит ничего);
 *   2) стемминг: срезаем ОДНО самое длинное известное окончание, если от слова остаётся ≥3 букв;
 *   3) беглая гласная: «ботинок»→«ботинк», «ремень»→«ремн», «платок»→«платк» — вторым вариантом
 *      стемма, а не срезанием «ок»/«ень» (срезание давало бы «плат», а «плат» — префикс «плать»,
 *      и «платок» вытаскивал бы «Платья»);
 *   4) матч: стеммы равны ИЛИ один префикс другого, но только если префикс ≥3 букв.
 *
 * Порог 3 — против ложных срабатываний: запрос в 1-2 буквы не может дать префиксный матч вообще,
 * поэтому «ко» не вываливает Комбинезоны+Кофты+Колготки+Конструкторы+Кошельки. Многословный
 * запрос — конъюнкция: каждый токен обязан найтись (в названии ИЛИ в имени группы).
 *
 * Каталог — ~45 строк, поэтому всё считается на каждый keystroke без кэша и мемоизации.
 */

/** Минимум букв в стемме — и после срезания окончания, и для префиксного матча. */
const MIN_STEM = 3;

/** Однобуквенные токены — служебные («и», «с»); в индекс не идут. */
const MIN_TOKEN = 2;

/**
 * Окончания, ОБЯЗАТЕЛЬНО от длинных к коротким (срезаем ровно одно, первое подошедшее).
 * Только именные/прилагательные — глаголов в каталоге вещей не бывает. «ек» здесь ради
 * «кошелёк» → «кошел» (⊂ «кошельк» из «Клатчи и кошельки»); «ок» сознательно НЕТ — его роль
 * играет беглая гласная (см. `fleetingStem`).
 */
const SUFFIXES = [
  'ами',
  'ями',
  'ого',
  'его',
  'ому',
  'ему',
  'ыми',
  'ими',
  'ей',
  'ев',
  'ов',
  'ам',
  'ям',
  'ах',
  'ях',
  'ые',
  'ый',
  'ий',
  'ая',
  'яя',
  'ое',
  'ее',
  'ие',
  'ых',
  'их',
  'ую',
  'юю',
  'ом',
  'ем',
  'ой',
  'ек',
  'а',
  'я',
  'ы',
  'и',
  'о',
  'е',
  'у',
  'ю',
  'ь',
  'й',
];

const VOWELS = 'аеиоуыэюя';
/** Гласные, выпадающие в косвенных формах: платОк→платки, ремЕнь→ремни. */
const FLEETING = 'ео';

const isVowel = (ch: string) => VOWELS.includes(ch);
const isConsonant = (ch: string) => ch.length === 1 && !isVowel(ch) && ch !== 'ь' && ch !== 'й';

/** Одно слово → стемм: срезает самое длинное известное окончание, оставляя ≥ MIN_STEM букв. */
export function stemRu(word: string): string {
  for (const suffix of SUFFIXES) {
    if (word.length - suffix.length >= MIN_STEM && word.endsWith(suffix)) {
      return word.slice(0, -suffix.length);
    }
  }
  return word;
}

/**
 * Вариант стемма с выпавшей беглой гласной: «платок»→«платк», «ботинок»→«ботинк»,
 * «ремен»(из «ремень»)→«ремн». Требует C-е/о-C на конце и ≥4 букв в результате — иначе «топ»
 * схлопнулся бы в «тп», и двухбуквенный мусор начал бы совпадать с запросами.
 */
function fleetingStem(stem: string): string | null {
  if (stem.length < 5) return null;
  const last = stem.charAt(stem.length - 1);
  const mid = stem.charAt(stem.length - 2);
  const prev = stem.charAt(stem.length - 3);
  if (!FLEETING.includes(mid) || !isConsonant(last) || !isConsonant(prev)) return null;
  return stem.slice(0, -2) + last;
}

/** Слово → 1-2 варианта стемма (второй — с выпавшей беглой гласной). */
function stemVariants(word: string): string[] {
  const base = stemRu(word);
  const alt = fleetingStem(base);
  return alt === null ? [base] : [base, alt];
}

/** Текст → токены-стеммы (по варианту на токен). Пустой массив = искать нечего. */
function indexText(text: string): string[][] {
  return text
    .toLowerCase()
    .replace(/ё/g, 'е')
    .split(/[^0-9a-zа-я]+/)
    .filter((t) => t.length >= MIN_TOKEN)
    .map(stemVariants);
}

/** Стеммы совпали: равны или один — префикс другого длиной ≥ MIN_STEM. */
function stemsOverlap(a: string, b: string): boolean {
  if (a === b) return true;
  if (a.length >= MIN_STEM && b.startsWith(a)) return true;
  if (b.length >= MIN_STEM && a.startsWith(b)) return true;
  return false;
}

const tokenMatches = (queryStems: string[], textStems: string[]): boolean =>
  queryStems.some((q) => textStems.some((t) => stemsOverlap(q, t)));

/**
 * Совпадает ли текст с запросом. Конъюнкция по токенам запроса: «детские платья» найдут только
 * то, где есть И «детск», И «плать». Пустой/мусорный запрос («и», «…») — false, а не «всё».
 */
export function matchesQuery(text: string, query: string): boolean {
  const q = indexText(query);
  if (q.length === 0) return false;
  const haystack = indexText(text);
  return q.every((qs) => haystack.some((ts) => tokenMatches(qs, ts)));
}

/** Минимум, нужный поиску от категории (структурно совместимо с `types/category.Category`). */
export interface SearchableCategory {
  name: string;
  group_key: string;
}

/** Минимум, нужный поиску от типовой группы. */
export interface SearchableGroup {
  key: string;
  name: string;
}

/**
 * Фильтр каталога по строке поиска. Порядок исходного массива (sort_order каталога) сохраняется.
 * Имя группы участвует в поиске наравне с названием категории — «обувь» обязана находить всю
 * группу, а не только «Домашнюю обувь».
 */
export function searchCategories<T extends SearchableCategory>(
  categories: readonly T[],
  groups: readonly SearchableGroup[],
  query: string,
): T[] {
  const q = indexText(query);
  if (q.length === 0) return [];
  const groupName = new Map(groups.map((g) => [g.key, g.name]));
  return categories.filter((c) => {
    const haystack = indexText(`${c.name} ${groupName.get(c.group_key) ?? ''}`);
    return q.every((qs) => haystack.some((ts) => tokenMatches(qs, ts)));
  });
}

/**
 * Слова-примеры в подсказках поиска. Живут рядом с матчингом СОЗНАТЕЛЬНО: раньше плейсхолдер
 * звал искать «платье», а поиск этого не умел (M-01). Тест
 * `categorySearch.test.ts` требует, чтобы каждое слово отсюда что-то находило в реальном каталоге,
 * — так копирайт и поиск больше не разъедутся молча.
 */
const HINTS = {
  adult: { placeholder: ['джинсы', 'платье'], empty: ['куртка', 'сумка'] },
  // «кубики» тут были до M-01 и не находили ничего: конструкторы в каталоге называются
  // «Конструкторы и настольные игры», кубиков нет вовсе.
  kids: { placeholder: ['комбинезон', 'конструктор'], empty: ['кофта', 'игрушка'] },
} as const;

/** Все слова-примеры из обеих подсказок — материал для регресс-теста копирайта. */
export const SEARCH_HINT_WORDS: readonly string[] = [
  ...HINTS.adult.placeholder,
  ...HINTS.adult.empty,
  ...HINTS.kids.placeholder,
  ...HINTS.kids.empty,
];

/** Плейсхолдер поля поиска. Собирается из `HINTS`, чтобы слова нельзя было поправить в обход. */
export function searchPlaceholder(kids: boolean): string {
  const words = kids ? HINTS.kids.placeholder : HINTS.adult.placeholder;
  return `Найди: ${words.join(', ')}…`;
}

/** Текст пустого экрана поиска. Слова — оттуда же, что и плейсхолдер. */
export function searchEmptyHint(kids: boolean): string {
  const words = kids ? HINTS.kids.empty : HINTS.adult.empty;
  return `Попробуй другое слово — например «${words[0]}» или «${words[1]}».`;
}
