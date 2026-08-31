/**
 * B-82, «смена фоток в карточке ленты с каким-то морганием». Регресс-замок на баг владельца
 * 2026-08-29.
 *
 * Причина (проверена по нативному коду expo-image 56, а не по симптому): `recyclingKey` собирался
 * из вещи И НОМЕРА КАДРА, а смена этого ключа означает для expo-image «вьюху отдали другой вещи,
 * сотри содержимое» — `ios/ImageView.swift:66` (`sdImageView.image = nil`) и
 * `android/ExpoImageViewWrapper.kt:149` (`clearViewBeforeChangingSource`). На каждом тапе кадр гас
 * в фон, и уже с фона новый проявлялся за 180 мс. Прогретый кэш от этого не спасал: картинка была
 * скачана, её стирали перед показом.
 *
 * ЧЕМ ПОДТВЕРЖДЕНО, ЧТО ПЕРЕМОНТИРОВАНИЯ БОЛЬШЕ НЕТ. Этот jest компонентов не рендерит (см.
 * jest.config.js — не jest-expo), поэтому «не перемонтировалось» проверяется не через рендер, а
 * двумя замками:
 *   1. свойством самого ключа: у функции НЕТ аргумента-кадра, поэтому листание физически не может
 *      его изменить (первый describe);
 *   2. проверкой call-site'ов: все четыре листалки берут ключ отсюда, а не собирают строку с
 *      индексом руками (второй describe). Именно руками собранная строка и была багом — причём
 *      в четырёх местах независимо, что и делает такой замок осмысленным.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { photoRecyclingKey } from '../photoPager';

describe('ключ ресайкла кадра', () => {
  it('не меняется от листания — у него нет аргумента-кадра', () => {
    // Именно это и есть исправление: подставить сюда номер кадра некуда.
    const keys = [0, 1, 2, 3, 4].map(() => photoRecyclingKey(7));
    expect(new Set(keys).size).toBe(1);
    expect(keys[0]).toBe('item-7');
  });

  it('меняется от вещи — ресайкл вьюхи между чужими вещами продолжает работать', () => {
    // Шторки — синглтоны: одна и та же вьюха показывает вещь за вещью, и вот ТУТ старый кадр
    // стирать обязательно, иначе на секунду видно чужую вещь.
    expect(photoRecyclingKey(7)).not.toBe(photoRecyclingKey(8));
  });

  it('разводит фото вещи и результат примерки', () => {
    // Кросс-фейд уместен между соседними снимками одной вещи и НЕуместен между вещью и надетой
    // вещью — перетекание одного в другое читается как глюк (то же решение в TryOnSheet).
    expect(photoRecyclingKey(7, 'tryon')).not.toBe(photoRecyclingKey(7));
  });
});

describe('листалки кадров', () => {
  // Все четыре поверхности, где человек листает фото ОДНОЙ вещи тапом. Список закрытый: пятая
  // появится — её сюда добавит тот, кто её напишет, и заодно прочтёт, почему ключ такой.
  const PAGERS = [
    'src/components/feed/SwipeCard.tsx',
    'src/components/favorites/FavoriteDetailSheet.tsx',
    'src/components/items/ItemPreviewSheet.tsx',
    'src/components/deals/DealItemSheet.tsx',
  ];

  /**
   * Все выражения `recyclingKey={…}` файла. Скобки считаем вручную, а не регуляркой: внутри живут
   * шаблонные строки с `${…}`, и наивный `[^}]*` обрезал бы выражение на первой же вложенной
   * скобке — то есть замок молча проверял бы огрызок и всегда был бы зелёным.
   */
  const recyclingKeyExpressions = (src: string): string[] => {
    const MARK = 'recyclingKey={';
    const out: string[] = [];
    for (let at = src.indexOf(MARK); at !== -1; at = src.indexOf(MARK, at + 1)) {
      let depth = 0;
      let i = at + MARK.length - 1;
      for (; i < src.length; i++) {
        if (src[i] === '{') depth += 1;
        else if (src[i] === '}' && --depth === 0) break;
      }
      out.push(src.slice(at + MARK.length, i));
    }
    return out;
  };

  const keysOf = (rel: string) => {
    // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
    const text = readFileSync(join(__dirname, '..', '..', '..', rel), 'utf8');
    expect(text.length).toBeGreaterThan(0);
    const keys = recyclingKeyExpressions(text);
    expect(keys.length).toBeGreaterThan(0);
    return keys;
  };

  it('сам разбор выражений переживает шаблонные строки', () => {
    // Мета-проверка замка: без неё «ключей с индексом не найдено» может значить и «их нет», и
    // «разбор сломался». Слева — ровно та форма, которая моргала.
    expect(recyclingKeyExpressions('recyclingKey={`${item.id}-${idx}`}')).toEqual([
      '`${item.id}-${idx}`',
    ]);
  });

  it.each(PAGERS)('%s берёт ключ кадра из photoRecyclingKey', (rel) => {
    // Хотя бы один ключ на файл — от хелпера (аватары владелицы в тех же файлах живут своей
    // жизнью и ключуются по человеку, их не трогаем).
    expect(keysOf(rel).some((k) => k.includes('photoRecyclingKey('))).toBe(true);
  });

  it.each(PAGERS)('%s не собирает ключ кадра из индекса руками', (rel) => {
    // Ровно та форма, что моргала: `${item.id}-${idx}` / `${item.id}-${shownIdx}` / slideIdx.
    expect(keysOf(rel).filter((k) => /\b\w*(?:idx|index)\b/i.test(k))).toEqual([]);
  });
});
