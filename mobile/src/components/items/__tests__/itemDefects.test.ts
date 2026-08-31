/**
 * B-84, «изъяны вещи не показываются в шторках». Регресс-замок на баг владельца: в ленте под фото
 * есть чипы дефектов и примечание к состоянию, а в шторке избранного и в шторке вещи из чужого
 * профиля их нет — при том, что решение «Хочу забрать» (и заморозка баллов под него) принимается
 * именно в шторке. Получатель обязан увидеть «есть пятно» ДО, а не после.
 *
 * Здесь заперто ПРАВИЛО «показывать или молчать», а не разметка (компоненты этот jest не рендерит,
 * см. jest.config.js — не jest-expo). Отдельным блоком — проверка по исходникам, что все три
 * шторки ходят через один блок и ни одна не собрала свой второй.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { itemDefectsContent } from '../defectsBlock';

describe('блок изъянов: когда он есть', () => {
  it('теги превращаются в человеческие подписи', () => {
    expect(itemDefectsContent({ flags: ['stain', 'pilling'], note: null })).toEqual({
      chips: ['есть пятно', 'катышки'],
      note: null,
    });
  });

  it('примечание показывается и само по себе, без единого тега', () => {
    // Хозяйка написала «манжет чуть вытянут» руками — это ровно тот факт, ради которого блок и
    // существует, и молчать о нём из-за пустого списка тегов нельзя.
    expect(itemDefectsContent({ flags: [], note: 'манжет чуть вытянут' })).toEqual({
      chips: [],
      note: 'манжет чуть вытянут',
    });
  });

  it('теги и примечание живут вместе', () => {
    expect(itemDefectsContent({ flags: ['tear'], note: 'дырка у шва, зашивается' })).toEqual({
      chips: ['есть дырка'],
      note: 'дырка у шва, зашивается',
    });
  });
});

describe('блок изъянов: когда его нет вовсе', () => {
  // `null` здесь значит «блока НЕТ», а не «блок пустой»: шторки раскладывают содержимое через
  // gap, и пустой контейнер оставил бы дырку между фактами и кнопкой.
  it('изъянов не заявлено', () => {
    expect(itemDefectsContent({ flags: [], note: null })).toBeNull();
    expect(itemDefectsContent({ flags: null, note: null })).toBeNull();
  });

  it('старый бэк поля не прислал вовсе', () => {
    // OTA доезжает до людей раньше, чем деплой серверной половины: до тех пор ответ приходит без
    // полей, и это обязано выглядеть ровно как раньше — без блока, а не с пустым блоком.
    expect(itemDefectsContent({ flags: undefined, note: undefined })).toBeNull();
  });

  it('пришли только теги, которых клиент ещё не знает', () => {
    // Вокабуляр расширяется на бэке независимо от мобилки, `defectChips` незнакомое молча
    // выбрасывает — и остаться должен НОЛЬ чипов, а не пустой ряд под заголовком.
    expect(itemDefectsContent({ flags: ['moth_holes_2027'], note: null })).toBeNull();
  });

  it('примечание из одних пробелов — это не текст', () => {
    expect(itemDefectsContent({ flags: [], note: '   ' })).toBeNull();
    expect(itemDefectsContent({ flags: [], note: '\n' })).toBeNull();
  });

  it('знакомый тег вытягивает блок, даже если рядом незнакомые', () => {
    expect(itemDefectsContent({ flags: ['moth_holes_2027', 'stain'], note: null })).toEqual({
      chips: ['есть пятно'],
      note: null,
    });
  });
});

describe('один блок на все шторки', () => {
  // Замок на «третий вид»: правило и стили живут в ../ItemDefects, ни одна шторка не собирает
  // ряд чипов заново. Ровно размазанность такого решения по разметке и дала B-80.
  const SURFACES = [
    'src/components/favorites/FavoriteDetailSheet.tsx',
    'src/components/items/ItemPreviewSheet.tsx',
    'src/components/deals/DealItemSheet.tsx',
  ];

  const read = (rel: string) => {
    // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
    const text = readFileSync(join(__dirname, '..', '..', '..', '..', rel), 'utf8');
    expect(text.length).toBeGreaterThan(0);
    return text;
  };

  it.each(SURFACES)('%s рисует изъяны общим блоком', (rel) => {
    expect(read(rel)).toContain('<ItemDefects');
  });

  it.each(SURFACES)('%s не собирает ряд чипов своей разметкой', (rel) => {
    const src = read(rel);
    // `defectChips` зовёт только сам блок (и карточка ленты, у которой другой фон и свои стили).
    expect(src).not.toContain('defectChips(');
    expect(src).not.toContain('defectChip');
  });
});
