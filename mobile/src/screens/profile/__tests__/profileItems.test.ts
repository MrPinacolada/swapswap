/**
 * B-86, экран чужого профиля. Два замка:
 *
 *   1. «сетевая ошибка выдаётся как „у человека ничего нет“» — загрузка списка кончалась
 *      `.catch(() => setItems([]))`, и таймаут превращался в текст «Пока нечего отдать»:
 *      приложение сообщало про другого человека факт, которого не знает;
 *   2. «грид молча обрывается на 20 вещах» — ручка страничная, но `page` не рос, а `onEndReached`
 *      не был подключён вовсе.
 *
 * Плюс мигание «Без имени» вместо настоящего имени: спиннер гас по общему условию на две разные
 * загрузки, и быстрый ответ списка успевал показать заглушку имени как факт.
 *
 * Компоненты этот jest не рендерит (jest.config.js — не jest-expo), поэтому заперты ПРАВИЛА, через
 * которые экран и ходит, а сам факт «ходит» проверен по исходнику внизу файла.
 */

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import {
  appendUniquePage,
  canLoadMore,
  givingSectionLabel,
  isLastPage,
  profileGridState,
  profileHeadState,
} from '../profileItems';

const PAGE = 20;

describe('три состояния грида различимы', () => {
  it('первая страница ещё летит — это загрузка, а не пустота', () => {
    expect(profileGridState({ items: null, failed: false })).toBe('loading');
  });

  it('список не приехал — это ОШИБКА, а не «нечего отдать»', () => {
    // Тот самый баг: `failed` и «пусто» обязаны расходиться, иначе экран врёт про человека.
    expect(profileGridState({ items: null, failed: true })).toBe('failed');
    expect(profileGridState({ items: null, failed: true })).not.toBe(
      profileGridState({ items: [], failed: false }),
    );
  });

  it('список приехал пустым — вот теперь честная пустота', () => {
    expect(profileGridState({ items: [], failed: false })).toBe('empty');
  });

  it('есть вещи — грид', () => {
    expect(profileGridState({ items: [{}, {}], failed: false })).toBe('list');
  });

  it('неудачная перезагрузка не стирает уже показанные вещи', () => {
    // Увидеть двадцать вещей, которые уже на экране, полезнее, чем экран ошибки вместо них.
    expect(profileGridState({ items: [{}], failed: true })).toBe('list');
  });
});

describe('шапка не выдаёт заглушку за факт', () => {
  it('профиля ещё нет — состояние загрузки, а не «Без имени»', () => {
    expect(profileHeadState(null)).toEqual({ kind: 'loading' });
  });

  it('имя не заполнено — вот это и есть «Без имени»', () => {
    // Осмысленный ответ про человека: он существует, имени не указал. Показывать его ДО ответа
    // сервера нельзя — именно это и мигало при быстром ответе списка.
    expect(profileHeadState({ name: null, is_deleted: false })).toEqual({
      kind: 'ready',
      name: 'Без имени',
      deleted: false,
    });
    expect(profileHeadState({ name: '   ', is_deleted: false })).toEqual({
      kind: 'ready',
      name: 'Без имени',
      deleted: false,
    });
  });

  it('имя есть — показываем его', () => {
    expect(profileHeadState({ name: 'Вера', is_deleted: false })).toEqual({
      kind: 'ready',
      name: 'Вера',
      deleted: false,
    });
  });

  it('удалённый аккаунт называется своим состоянием', () => {
    expect(profileHeadState({ name: 'Вера', is_deleted: true })).toEqual({
      kind: 'ready',
      name: 'Участник удалён',
      deleted: true,
    });
  });
});

describe('счётчик в заголовке секции', () => {
  it('показывает серверное число, а не длину первой страницы', () => {
    // Ради этого счётчик и нужен: на экране 20 карточек, а всего вещей 47.
    expect(givingSectionLabel({ itemsCount: 47, shown: 20 })).toBe('Отдаёт сейчас · 47');
  });

  it('догрузили больше, чем было в снимке профиля — верим тому, что видно', () => {
    // `items_count` снят в момент чтения профиля; вещь, добавленная между запросами, не должна
    // давать «· 20» над двадцатью одной карточкой.
    expect(givingSectionLabel({ itemsCount: 20, shown: 21 })).toBe('Отдаёт сейчас · 21');
  });

  it('старый бэк без счётчика — считаем по тому, что показано', () => {
    expect(givingSectionLabel({ itemsCount: undefined, shown: 3 })).toBe('Отдаёт сейчас · 3');
  });

  it('отдавать нечего — заголовка секции нет вовсе', () => {
    expect(givingSectionLabel({ itemsCount: 0, shown: 0 })).toBeNull();
  });
});

describe('догрузка не стреляет повторно, пока летит запрос', () => {
  const base = { loading: false, exhausted: false, loaded: PAGE };

  it('первая страница есть, конца не видно — можно', () => {
    expect(canLoadMore(base)).toBe(true);
  });

  it('запрос уже летит — второго не будет', () => {
    // onEndReached стреляет пачкой за один импульс скролла; без этой отсечки одна и та же
    // страница улетала бы на сервер несколько раз и приезжала бы дублями.
    expect(canLoadMore({ ...base, loading: true })).toBe(false);
  });

  it('список кончился — больше не спрашиваем', () => {
    expect(canLoadMore({ ...base, exhausted: true })).toBe(false);
  });

  it('первой страницы ещё нет — догружать нечего', () => {
    expect(canLoadMore({ ...base, loaded: null })).toBe(false);
    expect(canLoadMore({ ...base, loaded: 0 })).toBe(false);
  });

  it('короткая страница закрывает список, полная — нет', () => {
    expect(isLastPage(PAGE, PAGE)).toBe(false);
    expect(isLastPage(PAGE - 1, PAGE)).toBe(true);
    expect(isLastPage(0, PAGE)).toBe(true);
  });
});

describe('догрузка не дублирует вещи', () => {
  const item = (id: number) => ({ id });

  it('страница приклеивается в хвост', () => {
    expect(appendUniquePage([item(1), item(2)], [item(3)])).toEqual([item(1), item(2), item(3)]);
  });

  it('вещь, уже показанная выше, второй карточкой не становится', () => {
    // Пагинация offset'ная: пока человек листает, хозяйка снимает вещь — и вторая страница
    // сдвигается на позицию назад. Дубль это не только вторая карточка, но и падение FlatList
    // на повторяющемся ключе.
    expect(appendUniquePage([item(1), item(2)], [item(2), item(3)])).toEqual([
      item(1),
      item(2),
      item(3),
    ]);
  });

  it('целиком повторившаяся страница ничего не добавляет', () => {
    const cur = [item(1), item(2)];
    expect(appendUniquePage(cur, cur)).toEqual(cur);
  });

  it('первая страница на пустом списке', () => {
    expect(appendUniquePage(null, [item(1)])).toEqual([item(1)]);
  });
});

describe('экран ходит через эти правила, а не мимо них', () => {
  const read = () => {
    const text = readFileSync(
      join(__dirname, '..', '..', '..', '..', 'src/screens/profile/PublicProfileScreen.tsx'),
      'utf8',
    );
    expect(text.length).toBeGreaterThan(0);
    return text;
  };

  it('состояния грида и шапки берутся из правил', () => {
    const src = read();
    expect(src).toContain('profileGridState({');
    expect(src).toContain('profileHeadState(profile)');
    expect(src).toContain('givingSectionLabel({');
  });

  it('догрузка подключена и проходит через отсечку', () => {
    const src = read();
    expect(src).toContain('onEndReached={loadMore}');
    expect(src).toContain('canLoadMore({');
    expect(src).toContain('appendUniquePage(cur, more)');
  });

  it('пустой список больше не подставляется вместо отказа', () => {
    // Именно эта строка и была багом. Комментарии выбрасываем: в файле она осталась как запись
    // о том, что тут стояло раньше, и совпасть с самой собой не должна.
    const code = read()
      .split('\n')
      .filter((line) => !line.trimStart().startsWith('//') && !line.trimStart().startsWith('*'))
      .join('\n');
    expect(code).not.toContain('setItems([])');
  });
});
