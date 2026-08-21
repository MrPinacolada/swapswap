import { create } from 'zustand';

/**
 * Меню действий, привязанное к кнопке, которая его открыла (D-107, owner 2026-08-21).
 *
 * Почему не шторка. Сначала это меню жило вариантом `AppDialog`, и владелец справедливо спросил,
 * почему оно вылезает снизу: тап приходится по «•••» в правом верхнем углу карточки, а список
 * открывается у нижнего края экрана — палец и взгляд едут через весь экран ради двух пунктов.
 * Шторка осталась там, где она права: у ВОПРОСОВ («убрать вещь?») — им и положено занимать
 * центр внимания, потому что на них надо ответить. Меню же — продолжение нажатой кнопки, и
 * появляться оно обязано рядом с ней.
 *
 * Store + один хост, а не компонент с ref — по той же причине, что у `store/dialog`: так меню
 * доступно и из компонента, и из обычной async-функции, и в дереве оно ровно одно.
 */
export interface MenuAction {
  id: string;
  label: string;
  /** `danger` — необратимое действие. Красного в палитре нет, помечаем глубокой розой. */
  tone?: 'default' | 'danger';
  /** Имя иконки Ionicons слева от строки. */
  icon?: string;
}

/** Прямоугольник кнопки-якоря в координатах ОКНА (`measureInWindow`). */
export interface MenuAnchor {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface MenuRequest {
  anchor: MenuAnchor;
  actions: MenuAction[];
}

// Заголовка у меню НЕТ намеренно. Он был, и владелец сразу его отбил: меню всплывает вплотную к
// карточке, где название вещи уже написано крупно, — подпись дублировала строку в сантиметре над
// собой. У шторки заголовок нужен (она приезжает от нижнего края, вне всякого контекста), у
// привязанного меню контекст — сама позиция.

interface MenuState {
  request: (MenuRequest & { key: number }) | null;
  settle: (id: string | null) => void;
  open: (req: MenuRequest, resolve: (id: string | null) => void) => void;
}

let seq = 0;
/** Живёт вне store: трогать его может только `open`/`settle`. */
let pending: ((id: string | null) => void) | null = null;

export const useMenu = create<MenuState>((set) => ({
  request: null,
  open: (req, resolve) => {
    // Один слот. Второе меню поверх первого закрывает первое как ОТМЕНУ — висящий промис не
    // должен разрешиться выбором, которого человек не делал.
    pending?.(null);
    pending = resolve;
    seq += 1;
    set({ request: { ...req, key: seq } });
  },
  settle: (id) => {
    const done = pending;
    pending = null;
    set({ request: null });
    done?.(id);
  },
}));

/**
 * Открыть меню у кнопки. Возвращает id выбранного пункта либо null, если человек закрыл его
 * тапом мимо или аппаратной «назад».
 *
 * Кнопки «Отмена» в меню нет намеренно: тап мимо уже значит «передумал», а лишняя строка
 * удлиняет список ровно на тот пункт, который никто не ищет.
 */
export function anchoredMenu(req: MenuRequest): Promise<string | null> {
  return new Promise((resolve) => useMenu.getState().open(req, resolve));
}
