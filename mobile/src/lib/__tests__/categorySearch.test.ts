/**
 * M-01 (внешний QA, PrimeTestLab #6245, Android 14, прод 0.1.0). Регресс-замок на поиск в пикере
 * категорий: «платье» отдавало «Ничего не нашлось», потому что фильтр был подстрочным
 * (`'платья'.includes('платье')` = false). Каталог назван во множественном ЦЕЛИКОМ, а человек
 * называет вещь, которую отдаёт, в единственном — то есть не работал основной способ ввода.
 *
 * Второй замок — на копирайт. Плейсхолдер сам звал искать «платье», пустой экран советовал
 * «куртка»/«сумка», и все три слова не находили ничего: приложение подсказывало запросы, которые
 * само же не умело. Поэтому слова-примеры экспортируются из модуля поиска, а тест ниже требует,
 * чтобы каждое из них что-то находило В КАТАЛОГЕ.
 *
 * Каталог — не выдуманный: это `backend/app/services/category_service.py` (D-44, 45 атомиков в 10
 * типовых группах) на дату правки. Расхождение фикстуры с бэком некритично для смысла тестов
 * (проверяется алгоритм, не сид), но при заметном расхождении фикстуру стоит перегенерировать.
 */

import {
  SEARCH_HINT_WORDS,
  matchesQuery,
  searchCategories,
  searchEmptyHint,
  searchPlaceholder,
  stemRu,
} from '../categorySearch';

const GROUPS = [
  { key: 'TOPS', name: 'Верх' },
  { key: 'BOTTOMS', name: 'Низ' },
  { key: 'DRESSES', name: 'Платья' },
  { key: 'OUTERWEAR', name: 'Верхняя одежда' },
  { key: 'FOOTWEAR', name: 'Обувь' },
  { key: 'BAGS', name: 'Сумки' },
  { key: 'ACCESSORIES', name: 'Аксессуары' },
  { key: 'UNDERWEAR_HOME', name: 'Домашнее' },
  { key: 'SWIMWEAR', name: 'Пляжное' },
  { key: 'KIDS', name: 'Детское' },
];

const CATEGORIES = [
  { id: 1, key: 'TOPS_TSHIRTS', name: 'Футболки и майки', group_key: 'TOPS' },
  { id: 2, key: 'TOPS_SHIRTS', name: 'Рубашки и блузки', group_key: 'TOPS' },
  { id: 3, key: 'TOPS_SWEATERS', name: 'Свитеры и кофты', group_key: 'TOPS' },
  { id: 4, key: 'TOPS_HOODIES', name: 'Худи и свитшоты', group_key: 'TOPS' },
  { id: 5, key: 'TOPS_TOPS', name: 'Топы', group_key: 'TOPS' },
  { id: 6, key: 'BOTTOMS_JEANS', name: 'Джинсы', group_key: 'BOTTOMS' },
  { id: 7, key: 'BOTTOMS_PANTS', name: 'Брюки', group_key: 'BOTTOMS' },
  { id: 8, key: 'BOTTOMS_SKIRTS', name: 'Юбки', group_key: 'BOTTOMS' },
  { id: 9, key: 'BOTTOMS_SHORTS', name: 'Шорты', group_key: 'BOTTOMS' },
  { id: 10, key: 'BOTTOMS_LEGGINGS', name: 'Легинсы', group_key: 'BOTTOMS' },
  { id: 11, key: 'DRESSES_DRESSES', name: 'Платья', group_key: 'DRESSES' },
  { id: 12, key: 'DRESSES_JUMPSUITS', name: 'Комбинезоны', group_key: 'DRESSES' },
  { id: 13, key: 'DRESSES_SUNDRESSES', name: 'Сарафаны', group_key: 'DRESSES' },
  { id: 14, key: 'OUTERWEAR_JACKETS', name: 'Куртки', group_key: 'OUTERWEAR' },
  { id: 15, key: 'OUTERWEAR_COATS', name: 'Пальто', group_key: 'OUTERWEAR' },
  { id: 16, key: 'OUTERWEAR_PUFFERS', name: 'Пуховики и парки', group_key: 'OUTERWEAR' },
  { id: 17, key: 'OUTERWEAR_RAINCOATS', name: 'Плащи и ветровки', group_key: 'OUTERWEAR' },
  { id: 18, key: 'OUTERWEAR_VESTS', name: 'Жилеты', group_key: 'OUTERWEAR' },
  { id: 19, key: 'FOOTWEAR_SNEAKERS', name: 'Кроссовки и кеды', group_key: 'FOOTWEAR' },
  { id: 20, key: 'FOOTWEAR_BOOTS', name: 'Ботинки и сапоги', group_key: 'FOOTWEAR' },
  { id: 21, key: 'FOOTWEAR_SHOES', name: 'Туфли', group_key: 'FOOTWEAR' },
  { id: 22, key: 'FOOTWEAR_SANDALS', name: 'Босоножки', group_key: 'FOOTWEAR' },
  { id: 23, key: 'FOOTWEAR_HOME', name: 'Домашняя обувь', group_key: 'FOOTWEAR' },
  { id: 24, key: 'BAGS_BAGS', name: 'Сумки', group_key: 'BAGS' },
  { id: 25, key: 'BAGS_BACKPACKS', name: 'Рюкзаки', group_key: 'BAGS' },
  { id: 26, key: 'BAGS_CLUTCHES', name: 'Клатчи и кошельки', group_key: 'BAGS' },
  { id: 27, key: 'ACC_HATS', name: 'Шапки', group_key: 'ACCESSORIES' },
  { id: 28, key: 'ACC_SCARVES', name: 'Шарфы и платки', group_key: 'ACCESSORIES' },
  { id: 29, key: 'ACC_GLOVES', name: 'Перчатки', group_key: 'ACCESSORIES' },
  { id: 30, key: 'ACC_BELTS', name: 'Ремни', group_key: 'ACCESSORIES' },
  { id: 31, key: 'ACC_GLASSES', name: 'Очки', group_key: 'ACCESSORIES' },
  { id: 32, key: 'ACC_JEWELRY', name: 'Украшения', group_key: 'ACCESSORIES' },
  { id: 33, key: 'UNDER_SLEEPWEAR', name: 'Пижамы и халаты', group_key: 'UNDERWEAR_HOME' },
  { id: 34, key: 'UNDER_TIGHTS', name: 'Колготки', group_key: 'UNDERWEAR_HOME' },
  { id: 35, key: 'SWIM_BEACHWEAR', name: 'Пляжная одежда', group_key: 'SWIMWEAR' },
  { id: 36, key: 'KIDS_TOPS', name: 'Детские футболки и кофты', group_key: 'KIDS' },
  { id: 37, key: 'KIDS_BOTTOMS', name: 'Детские штаны и шорты', group_key: 'KIDS' },
  { id: 38, key: 'KIDS_DRESSES', name: 'Детские платья и юбки', group_key: 'KIDS' },
  { id: 39, key: 'KIDS_OUTERWEAR', name: 'Детская верхняя одежда', group_key: 'KIDS' },
  { id: 40, key: 'KIDS_FOOTWEAR', name: 'Детская обувь', group_key: 'KIDS' },
  { id: 41, key: 'KIDS_CLOTHING', name: 'Детская одежда (другое)', group_key: 'KIDS' },
  { id: 42, key: 'KIDS_ACCESSORIES', name: 'Детские аксессуары', group_key: 'KIDS' },
  { id: 43, key: 'KIDS_TOYS', name: 'Игрушки', group_key: 'KIDS' },
  { id: 44, key: 'KIDS_TOYS_SETS', name: 'Конструкторы и настольные игры', group_key: 'KIDS' },
  { id: 45, key: 'KIDS_BOOKS', name: 'Детские книги', group_key: 'KIDS' },
];

/** Названия найденного — в порядке каталога (порядок пикера тест не меняет). */
const find = (query: string): string[] =>
  searchCategories(CATEGORIES, GROUPS, query).map((c) => c.name);

describe('M-01: единственное число находит категорию', () => {
  it('«платье» находит «Платья» и «Детские платья и юбки» (сам баг из отчёта)', () => {
    const found = find('платье');
    expect(found).toContain('Платья');
    expect(found).toContain('Детские платья и юбки');
  });

  it('«платье» и «платья» дают одно и то же — число не влияет на выдачу', () => {
    expect(find('платье')).toEqual(find('платья'));
  });

  it('«куртка» находит «Куртки»', () => {
    expect(find('куртка')).toContain('Куртки');
  });

  it('«сумка» находит «Сумки»', () => {
    expect(find('сумка')).toContain('Сумки');
  });

  it('«джинсы» продолжает работать (не сломали то, что и так работало)', () => {
    expect(find('джинсы')).toEqual(['Джинсы']);
  });

  it('множественное число тоже переживает: «куртки», «сумки», «юбки»', () => {
    expect(find('куртки')).toContain('Куртки');
    expect(find('сумки')).toContain('Сумки');
    expect(find('юбки')).toContain('Юбки');
  });

  it('когда пользователь пишет длиннее названия: «жилетка» → «Жилеты»', () => {
    expect(find('жилетка')).toEqual(['Жилеты']);
  });

  it('беглая гласная: «ботинок», «кроссовок», «ремень», «платок»', () => {
    expect(find('ботинок')).toEqual(['Ботинки и сапоги']);
    expect(find('кроссовок')).toEqual(['Кроссовки и кеды']);
    expect(find('ремень')).toEqual(['Ремни']);
    expect(find('платок')).toEqual(['Шарфы и платки']);
  });

  it('ё и е — одно и то же: «кошелёк» = «кошелек»', () => {
    expect(find('кошелёк')).toEqual(['Клатчи и кошельки']);
    expect(find('кошелек')).toEqual(find('кошелёк'));
  });

  it('регистр и пробелы по краям не мешают', () => {
    expect(find('  ПлАтЬе ')).toEqual(find('платье'));
  });
});

describe('поиск по имени группы (поведение до M-01 — не потеряно)', () => {
  it('«обувь» отдаёт всю группу, а не только «Домашнюю обувь»', () => {
    const found = find('обувь');
    expect(found).toContain('Кроссовки и кеды');
    expect(found).toContain('Туфли');
    expect(found).toContain('Домашняя обувь');
  });

  it('«Платья» отдаёт группу целиком — ровно как в отчёте QA', () => {
    expect(find('Платья')).toEqual([
      'Платья',
      'Комбинезоны',
      'Сарафаны',
      'Детские платья и юбки',
    ]);
  });

  it('имя группы тоже склоняется: «детское» ≈ «детская» ≈ «детские»', () => {
    expect(find('детская')).toEqual(find('детское'));
    expect(find('детские')).toEqual(find('детское'));
    expect(find('детское')).toContain('Игрушки'); // через имя группы «Детское»
  });
});

describe('многословный запрос — все токены обязаны найтись', () => {
  it('«детские платья» сужает до детской категории', () => {
    expect(find('детские платья')).toEqual(['Детские платья и юбки']);
  });

  it('порядок слов не важен', () => {
    expect(find('платья детские')).toEqual(find('детские платья'));
  });

  it('лишнее слово, которого нет ни в названии, ни в группе, обнуляет выдачу', () => {
    expect(find('детские платья вечерние')).toEqual([]);
  });

  it('союз «и» внутри названия не считается токеном и ничего не ломает', () => {
    expect(find('футболки и майки')).toEqual(['Футболки и майки']);
  });
});

describe('ложные срабатывания важнее полноты', () => {
  it('мусорный запрос не находит ничего', () => {
    expect(find('ыаыа')).toEqual([]);
    expect(find('zzz')).toEqual([]);
    expect(find('???')).toEqual([]);
  });

  it('пустой запрос ничего не отдаёт (пикер в этом режиме показывает группы)', () => {
    expect(find('')).toEqual([]);
    expect(find('   ')).toEqual([]);
  });

  it('короткий запрос ищет ПРЕФИКСОМ, а не подстрокой', () => {
    // Владелец 23.09: «надо чтобы он с первой буквы работал». Десяток строк на одну букву — не
    // ложное срабатывание, а работающий фильтр; ложным было бы совпадение в середине слова.
    const starts = (name: string, prefix: string): boolean =>
      `${name} ${GROUPS.find((g) => g.key === CATEGORIES.find((c) => c.name === name)!.group_key)!.name}`
        .toLowerCase()
        .split(/[^а-яa-z]+/)
        .some((w) => w.startsWith(prefix));
    for (const q of ['д', 'ю', 'кр', 'дж', 'пла', 'ко']) {
      const found = find(q);
      expect(found.every((name) => starts(name, q))).toBe(true);
    }
  });

  it('буквы, с которых в каталоге ничего не начинается, не находят ничего', () => {
    for (const q of ['ы', 'ь', 'ъ', 'ф', 'э']) {
      // «ф» — только «Футболки…», поэтому его тут нет; проверяем настоящие пустышки.
      if (q === 'ф') continue;
      expect(find(q)).toEqual([]);
    }
  });

  it('первая буква уже отдаёт то, что человек печатает', () => {
    expect(find('дж')).toEqual(['Джинсы']);
    expect(find('ю')).toContain('Юбки');
    expect(find('кр')).toEqual(['Кроссовки и кеды']);
    // Одна буква даёт список, а не пустоту, и он сужается со второй.
    expect(find('к').length).toBeGreaterThan(find('ко').length);
    expect(find('ко')).toEqual(expect.arrayContaining(['Комбинезоны', 'Колготки']));
  });

  it('«платок» не притаскивает «Платья» (беглая гласная, а не срезание «ок»)', () => {
    expect(find('платок')).not.toContain('Платья');
  });

  it('«платье» не притаскивает «Шарфы и платки»', () => {
    expect(find('платье')).not.toContain('Шарфы и платки');
  });

  it('три буквы дают заметно меньше половины каталога', () => {
    // Худший случай — «вер» (группа «Верх» + «Верхняя одежда»): 11 из 45.
    const letters = 'абвгдежзиклмнопрстуфхцчшэюя'.split('');
    for (const a of letters) {
      for (const b of letters) {
        for (const c of letters) {
          expect(find(a + b + c).length).toBeLessThanOrEqual(CATEGORIES.length / 3);
        }
      }
    }
  });
});

describe('подсказки поиска не расходятся с самим поиском', () => {
  // ЭТО и есть замок на M-01-«хуже-чем-баг»: плейсхолдер звал искать «платье», пустой экран —
  // «куртка»/«сумка», и ни одно из слов не находило ничего. Слово-пример, которое ничего не
  // находит, — это тупик, в который приложение отправляет пользователя своими же руками.
  it('каждое слово-пример из плейсхолдера и пустого экрана что-то находит', () => {
    for (const word of SEARCH_HINT_WORDS) {
      expect({ word, found: find(word).length > 0 }).toEqual({ word, found: true });
    }
  });

  it('тексты подсказок собраны из тех же слов, что проверены выше', () => {
    for (const kids of [false, true]) {
      const copy = `${searchPlaceholder(kids)} ${searchEmptyHint(kids)}`;
      const used = SEARCH_HINT_WORDS.filter((w) => copy.includes(w));
      expect(used.length).toBe(4); // 2 в плейсхолдере + 2 в пустом экране
    }
  });

  it('плейсхолдер и пустой экран у детского слоя свои', () => {
    expect(searchPlaceholder(true)).not.toBe(searchPlaceholder(false));
    expect(searchEmptyHint(true)).not.toBe(searchEmptyHint(false));
  });
});

describe('стеммер (кирпич, на котором всё держится)', () => {
  it('сводит формы одного слова к одному стемму', () => {
    expect(stemRu('платье')).toBe(stemRu('платья'));
    expect(stemRu('куртка')).toBe(stemRu('куртки'));
    expect(stemRu('детская')).toBe(stemRu('детские'));
    expect(stemRu('детское')).toBe(stemRu('детский'));
  });

  it('не срезает окончание, если от слова осталось бы меньше трёх букв', () => {
    expect(stemRu('топ')).toBe('топ');
    expect(stemRu('низ')).toBe('низ');
    expect(stemRu('юбки')).toBe('юбк');
  });

  it('matchesQuery — та же логика на голом тексте (для переиспользования)', () => {
    expect(matchesQuery('Платья', 'платье')).toBe(true);
    expect(matchesQuery('Платья', 'куртка')).toBe(false);
    expect(matchesQuery('Детские платья и юбки', 'детские платья')).toBe(true);
    expect(matchesQuery('Платья', '')).toBe(false);
  });
});
