/**
 * B-80, «добавить в гардероб можно дважды». Регресс-замок на баг владельца 2026-08-29: «открыл
 * карточку избранного — добавил в гардероб — закрыл карточку — открыл ещё раз и опять можешь
 * добавить в гардероб».
 *
 * B-83: та же строка появилась во второй шторке — у вещи из чужого профиля («нет возможности
 * добавить в гардероб как из избранного», owner 2026-08-29). Правило и рендер общие, поэтому
 * замок остался один; внизу файла к нему добавлена проверка, что второй копии не завелось.
 *
 * Причина была не в сервере (там добавление идемпотентно, вторая копия не заводилась), а в том,
 * что факт «уже добавила» жил в `useState` шторки и умирал вместе с ней. Поэтому здесь заперты
 * СВОЙСТВА нового правила, а не разметка:
 *   1. факт с сервера переживает переоткрытие шторки — состояние «в гардеробе» видно и БЕЗ
 *      локального флага (это и есть «переживает перезапуск приложения»);
 *   2. оптимистичный отклик работает до перечитывания списка — сервер, ещё не знающий о только
 *      что сделанном добавлении, не стирает его;
 *   3. пока запрос летит, «в гардеробе» не пишется;
 *   4. `hidden` перебивает всё — у скрытой строки состояния не бывает;
 *   5. старый бэк без поля ведёт себя ровно как раньше, а не рисует ложное «в гардеробе».
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { wardrobeRowState } from '../wardrobeRow';
import type { WardrobeRowInput } from '../wardrobeRow';

/** Доступная вещь, фича включена, ничего не летит, ничего не добавлено. */
const base: WardrobeRowInput = {
  enabled: true,
  available: true,
  raceGone: false,
  inWardrobe: false,
  justSaved: false,
  saving: false,
};

const state = (patch: Partial<WardrobeRowInput> = {}) => wardrobeRowState({ ...base, ...patch });

describe('строка «В гардероб»', () => {
  it('у не добавленной вещи зовёт добавить', () => {
    expect(state()).toBe('idle');
  });

  it('состояние «уже в гардеробе» берётся с сервера и живёт БЕЗ локального флага', () => {
    // Это и есть переоткрытая шторка: локальная память сброшена (`justSaved: false`), остался
    // только ответ сервера. Раньше в этой точке строка снова звала добавить.
    expect(state({ inWardrobe: true, justSaved: false })).toBe('saved');
  });

  it('оптимистичный отклик держится, пока сервер о добавлении ещё не знает', () => {
    // Список перечитан не был — вещь приедет с `in_wardrobe: false` до ближайшего getFavorites.
    // «Побеждающий» сервер стёр бы только что сделанное действие прямо под пальцем.
    expect(state({ inWardrobe: false, justSaved: true })).toBe('saved');
  });

  it('пока запрос летит, «в гардеробе» не пишется', () => {
    expect(state({ saving: true })).toBe('saving');
    expect(state({ saving: true, inWardrobe: true })).toBe('saving');
  });

  it('старый бэк без поля ведёт себя как «не добавлено», а не как «добавлено»', () => {
    expect(state({ inWardrobe: undefined })).toBe('idle');
    expect(state({ inWardrobe: undefined, justSaved: true })).toBe('saved');
  });

  it('«сервер не считал» (null, B-83) — это не «нет», но и не «да»', () => {
    // Так приезжает вещь из ленты: признак в контракте есть, но лента его намеренно не считает.
    // Соврать «уже в гардеробе» страшнее, чем предложить добавить повторно: добавление
    // идемпотентно, а ложное «в гардеробе» прячет действие насовсем.
    expect(state({ inWardrobe: null })).toBe('idle');
    // И оптимистичный отклик поверх «не знаем» обязан работать — иначе тап в профильной шторке
    // не ответил бы вообще ничем до перечитывания списка.
    expect(state({ inWardrobe: null, justSaved: true })).toBe('saved');
  });
});

describe('шторка вещи из чужого профиля (B-83)', () => {
  // Это ровно тот сценарий, который в избранном был багом B-80, а в профиле не существовал
  // вовсе: строки там раньше не было. Проверяем на входах ИМЕННО этой шторки — вещь из профиля
  // всегда доступна (ручка отдаёт только ACTIVE), поле приезжает с сервера.
  const profile = (patch: Partial<WardrobeRowInput> = {}) =>
    wardrobeRowState({ ...base, available: true, ...patch });

  it('переоткрытие шторки не стирает добавление: факт пришёл с сервера', () => {
    // `open()` сбрасывает локальные флаги — остаётся только ответ сервера, и он обязан держать.
    expect(profile({ inWardrobe: true, justSaved: false, saving: false })).toBe('saved');
  });

  it('оптимистичный отклик держится, пока профиль не перечитан', () => {
    expect(profile({ inWardrobe: false, justSaved: true })).toBe('saved');
  });

  it('вещь увели, пока шторку разглядывали (404 от from-feed) — строки нет', () => {
    expect(profile({ raceGone: true })).toBe('hidden');
    expect(profile({ raceGone: true, justSaved: true })).toBe('hidden');
  });

  it('гардероб выключен флагом — строки нет и здесь', () => {
    expect(profile({ enabled: false, inWardrobe: true })).toBe('hidden');
  });
});

describe('одна строка на обе шторки', () => {
  // Замок на «второй визуальный язык»: рендер строки живёт в ../WardrobeSaveRow, и ни одна из
  // шторок не собирает её заново. Компоненты этот jest не рендерит (см. jest.config.js — не
  // jest-expo), поэтому проверяем по исходникам — тем же приёмом, что в lib/__tests__/photoPager.
  const SHEETS = [
    'src/components/favorites/FavoriteDetailSheet.tsx',
    'src/components/items/ItemPreviewSheet.tsx',
  ];

  const read = (rel: string) => {
    // Промах по пути (файл переименовали/убрали) обязан упасть, а не тихо пройти пустой строкой.
    const text = readFileSync(join(__dirname, '..', '..', '..', '..', rel), 'utf8');
    expect(text.length).toBeGreaterThan(0);
    return text;
  };

  it.each(SHEETS)('%s берёт состояние строки из wardrobeRowState', (rel) => {
    expect(read(rel)).toContain('wardrobeRowState({');
  });

  it.each(SHEETS)('%s рисует строку общим компонентом, а не своей разметкой', (rel) => {
    const src = read(rel);
    expect(src).toContain('<WardrobeSaveRow');
    // Подписи строки живут ровно в одном файле. Всплыли в шторке — значит разметку скопировали,
    // и дальше две копии разъедутся молча (ровно так и жило правило до B-80).
    expect(src).not.toContain('Сохранить фото как референс');
    expect(src).not.toContain('В гардеробе');
  });
});

describe('когда строки нет вовсе', () => {
  it('фича выключена', () => {
    expect(state({ enabled: false })).toBe('hidden');
    // Даже про добавленную вещь: при выключенном гардеробе рассказывать о нём нечего.
    expect(state({ enabled: false, inWardrobe: true })).toBe('hidden');
  });

  it('вещь не принимается ручкой from-feed (забронирована / обновляется / отдана)', () => {
    expect(state({ available: false })).toBe('hidden');
    expect(state({ available: false, inWardrobe: true })).toBe('hidden');
  });

  it('вещь увели, пока шторка открыта (404 на добавлении)', () => {
    // Оптимистичный отклик тут ничего не меняет: повторный тап бил бы в ту же мёртвую ручку.
    expect(state({ raceGone: true })).toBe('hidden');
    expect(state({ raceGone: true, justSaved: true })).toBe('hidden');
    expect(state({ raceGone: true, saving: true })).toBe('hidden');
  });
});
