import AsyncStorage from '@react-native-async-storage/async-storage';

/**
 * Демо жеста в ленте (полароид, owner 2026-09-14): когда его показывать и когда перестать.
 *
 * Кругов ✕/♥ на кромке карточки нет, и без подсказки зрячему человеку нечем понять, что карточку
 * решают жестом. Карточка показывает жест сама, пока выполняются ОБА условия:
 * - в этой сессии колоду ещё не трогали (первое касание гасит демо до перезапуска приложения);
 * - человек ещё не сделал И лайк, И дизлайк. Оба решения подряд — доказательство, что механика
 *   понята, и подсказка больше не нужна никогда (owner: «до первого лайка И дизлайка»).
 *
 * Второе — в кэше приложения (AsyncStorage), не на бэке: это знание установки о самой себе, а не
 * факт про человека; нести его через сервер значило бы заводить поле ради одного bool. Как и
 * флаг онбординга, привязано к установке, а не к аккаунту.
 *
 * Модуль без React: дека читает `shouldDemo()` синхронно (гидрация идёт на загрузке модуля, и к
 * первой карточке уже успевает — лента ждёт сеть дольше, чем диск), пишет `noteTouched()` и
 * `noteSwipe(dir)`.
 */

const KEY = 'swap.feed.swipeDemo';

type Learned = { take: boolean; skip: boolean };

let learned: Learned = { take: false, skip: false };
let touched = false;

const done = (): boolean => learned.take && learned.skip;

/** Показывать ли демо на очередной карточке. */
export function shouldDemo(): boolean {
  return !touched && !done();
}

/** Колоду тронули (тап или драг): демо гаснет до перезапуска приложения. */
export function noteTouched(): void {
  touched = true;
}

/** Состоялось решение по карточке. Оба направления — и демо не вернётся никогда. */
export function noteSwipe(dir: 'take' | 'skip'): void {
  if (learned[dir]) return;
  learned = { ...learned, [dir]: true };
  void AsyncStorage.setItem(KEY, JSON.stringify(learned)).catch(() => undefined);
}

/** Для тестов: сброс в состояние свежей установки. */
export function resetForTests(): void {
  learned = { take: false, skip: false };
  touched = false;
}

// Гидрация один раз на загрузке модуля. Битая или отсутствующая запись = свежая установка.
void AsyncStorage.getItem(KEY)
  .then((v) => {
    if (!v) return;
    const parsed: unknown = JSON.parse(v);
    if (parsed && typeof parsed === 'object') {
      const p = parsed as Partial<Learned>;
      learned = { take: p.take === true, skip: p.skip === true };
    }
  })
  .catch(() => undefined);
