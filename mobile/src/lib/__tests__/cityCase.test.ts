/**
 * Предложный падеж города для копии («что люди отдают даром в Казани», спек §2.5). Таблица
 * обязана покрывать ровно те города, которые приложение вообще умеет ставить человеку
 * (`CITY_CENTERS` = зеркало `services/geo.py`): город из профиля, которого нет в таблице, молча
 * выкинет полстроки, и никто этого не заметит до отзыва пользователя.
 */
import { CITY_CENTERS } from '../cityCenters';
import { cityIn, CITY_PREPOSITIONAL } from '../cityCase';

describe('cityIn', () => {
  it('таблица покрывает все города гео-списка', () => {
    const missing = Object.keys(CITY_CENTERS).filter((c) => CITY_PREPOSITIONAL[c] == null);
    expect(missing).toEqual([]);
  });

  it('лишних городов в таблице нет (иначе разъезд с гео-списком)', () => {
    const extra = Object.keys(CITY_PREPOSITIONAL).filter((c) => CITY_CENTERS[c] == null);
    expect(extra).toEqual([]);
  });

  it('склоняемые, составные и несклоняемые', () => {
    expect(cityIn('Москва')).toBe('Москве');
    expect(cityIn('Казань')).toBe('Казани');
    expect(cityIn('Санкт-Петербург')).toBe('Санкт-Петербурге');
    expect(cityIn('Нижний Новгород')).toBe('Нижнем Новгороде');
    expect(cityIn('Ростов-на-Дону')).toBe('Ростове-на-Дону');
    expect(cityIn('Сочи')).toBe('Сочи');
    expect(cityIn('Тольятти')).toBe('Тольятти');
  });

  it('пусто и незнакомое — null: строку собирают без города, а не с выдуманной формой', () => {
    expect(cityIn(null)).toBeNull();
    expect(cityIn(undefined)).toBeNull();
    expect(cityIn('   ')).toBeNull();
    expect(cityIn('Урюпинск')).toBeNull();
    expect(cityIn('москва')).toBeNull();
  });

  it('пробелы по краям не мешают', () => {
    expect(cityIn('  Уфа ')).toBe('Уфе');
  });
});
