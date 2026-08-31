/**
 * B-89, «шторка импорта забывает добавленное». Регресс-замок на баг владельца: добавил вещь в
 * гардероб, закрыл шторку, открыл снова — и она опять предлагает её добавить (тот же класс, что
 * чинили в B-80: факт «уже добавила» жил в `useState` и умирал вместе со шторкой).
 *
 * Подставить вместо галочки серверный `in_wardrobe` было нельзя: счётчик на кнопке «Готово · N»
 * считает добавления ТЕКУЩЕЙ сессии и сразу показал бы весь шкаф. Поэтому решение другое: на
 * открытии в списке нет того, что в шкафу уже лежит, а добавленное при этой открытой шторке
 * остаётся на месте с галочкой.
 *
 * Заперты свойства правила, а не разметка (jest компонентов не рендерит, см. jest.config.js).
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { favoriteImportCandidates, favoriteImportTaken } from '../../../lib/wardrobe';

const SHEET = readFileSync(join(__dirname, '..', 'ImportFavoritesSheet.tsx'), 'utf8');

interface Fav {
  item_id: number;
  state: string;
  photos: string[];
  in_wardrobe?: boolean;
}

const fav = (patch: Partial<Fav> = {}): Fav => ({
  item_id: 1,
  state: 'available',
  photos: ['https://s3/1.jpg'],
  ...patch,
});

const ids = (list: Fav[]): number[] => list.map((f) => f.item_id);

describe('что шторка предлагает добавить', () => {
  it('вещь, которая уже в шкафу, не показывается', () => {
    const list = [fav({ item_id: 1, in_wardrobe: true }), fav({ item_id: 2, in_wardrobe: false })];
    expect(ids(favoriteImportCandidates(list))).toEqual([2]);
  });

  it('поле, которого ещё нет в ответе, ничего не прячет', () => {
    // Бэкенд и OTA катятся раздельно: `undefined` значит «сервер не сказал», а не «нет». Спрятать
    // лайк по догадке хуже, чем предложить добавить дважды.
    expect(ids(favoriteImportCandidates([fav({ item_id: 7 })]))).toEqual([7]);
  });

  it('фильтр не знает про текущую сессию — добавленное из списка не выпадает', () => {
    // Это и есть «добавленная остаётся с галочкой»: список снимается ОДИН РАЗ на открытии, из
    // снимка вещь уйти не может, потому что аргумента «уже добавлено» у функции нет вовсе.
    expect(favoriteImportCandidates.length).toBe(1);
    const opened = favoriteImportCandidates([fav({ item_id: 3, in_wardrobe: false })]);
    // Сервер узнал о добавлении, но список НЕ пересобирается: вещь на месте до закрытия шторки.
    expect(ids(opened)).toEqual([3]);
  });

  it('прежнее правило видимости не сломано', () => {
    const list = [
      fav({ item_id: 1, state: 'mine' }), // своя вещь на отдаче
      fav({ item_id: 2, state: 'pending' }), // на модерации — ручка её отвергнет
      fav({ item_id: 3, photos: [] }), // нечего показать плиткой
      fav({ item_id: 4, state: 'reserved' }), // ещё может вернуться — остаётся, но без кнопки
    ];
    expect(ids(favoriteImportCandidates(list))).toEqual([4]);
  });
});

describe('пустой список', () => {
  it('различает «лайков нет» и «всё лайкнутое уже в шкафу»', () => {
    // Иначе человеку, который всё перенёс, экран советует сделать то, что он только что сделал.
    const taken = [fav({ item_id: 1, in_wardrobe: true }), fav({ item_id: 2, in_wardrobe: true })];
    expect(favoriteImportCandidates(taken)).toEqual([]);
    expect(favoriteImportTaken(taken)).toHaveLength(2);

    expect(favoriteImportTaken([])).toEqual([]);
  });

  it('не считает «перенесённым» то, что и так не показывается', () => {
    // Своя вещь на отдаче в шторке не участвует вовсе: пустой список из-за неё — это «лайков
    // нет», а не «всё в шкафу».
    expect(favoriteImportTaken([fav({ state: 'mine', in_wardrobe: true })])).toEqual([]);
    expect(favoriteImportTaken([fav({ photos: [], in_wardrobe: true })])).toEqual([]);
  });

  it('старый бэк без поля не выдаёт себя за «всё перенесено»', () => {
    expect(favoriteImportTaken([fav({ item_id: 5 })])).toEqual([]);
  });
});

describe('шторка импорта', () => {
  it('снимает список один раз, на ответе сервера', () => {
    // Пересчёт на каждом рендере убирал бы вещь из-под пальца сразу после добавления.
    expect(SHEET.match(/favoriteImportCandidates\(/g)).toHaveLength(1);
    expect(SHEET).toMatch(/const offer = favoriteImportCandidates\(favs\);/);
    expect(SHEET).toMatch(/setItems\(offer\);/);
  });

  it('на рендере фильтрует только скрытое вручную — про шкаф там ни слова', () => {
    const visible = /const visible = [^;]+;/.exec(SHEET)?.[0] ?? '';
    expect(visible).toContain('dismissed');
    expect(visible).not.toContain('in_wardrobe');
  });

  it('пустое состояние различает два «пусто»', () => {
    expect(SHEET).toMatch(/favoriteImportTaken\(favs\)\.length > 0/);
    expect(SHEET).toMatch(/allTaken\s*\n?\s*\? 'Всё, что ты лайкнула, уже в гардеробе/);
  });

  it('счётчик «Готово · N» считает только эту сессию', () => {
    // `added` — локальный Set добавлений при открытой шторке. Считать по серверному признаку
    // значило бы показать «Готово · 12» сразу на открытии.
    expect(SHEET).toMatch(/const addedCount = added\.size;/);
    expect(SHEET).toMatch(/addedCount > 0 \? `Готово · \$\{addedCount\}` : 'Готово'/);
  });
});
