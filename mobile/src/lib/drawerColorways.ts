/**
 * D-99 «Цвет шкафа»: расцветки ящиков комода (impeccable-спека 2026-08-16).
 *
 * ПОЧЕМУ НЕПРОЗРАЧНЫЕ HEX'Ы, А НЕ rgba-АЛЬФЫ. Тумба раньше рисовалась одной переменной
 * `rgba(124,51,80, α)` поверх розовой сцены. Любой другой тон в такой модели композитится обратно
 * в пыльную розу: джинсовый #3f5570 при α .38 даёт серо-сиреневый #afa9b8, ореховый — розовый
 * тауп. Семь расцветок превратились бы в семь оттенков одной. Поэтому каждый слой несёт свой
 * непрозрачный цвет; структура рисунка и число слоёв не изменились.
 *
 * ЧТО ДЕРЖИТ ПАЛИТРУ ВМЕСТЕ. Лестница СВЕТЛОТ снята с уже одобренного мовного ящика и сделана
 * законом: у всех расцветок слои стоят на одних L* (фасад 93.8 → корпус 75.6 → боковина 68.6 →
 * ручка 57.5 → проём 53.1), меняются только тон и насыщенность. Отсюда контрасты одинаковы по
 * построению (фасад/корпус 1.66, фасад/ручка 2.95) — рисунок не может «сломаться» на какой-то
 * одной расцветке. Это и есть принятый owner'ом принцип «контраст светлотой, не насыщенностью»,
 * доведённый до инварианта. Хрома корпуса держится в 0.007–0.058 OKLCH: «детское» начинается
 * примерно с 0.10, мы туда не подходим.
 *
 * ЗЕЛЁНОГО НЕТ СОЗНАТЕЛЬНО — он занят семантикой «отдаю» (DESIGN.md). «Мёд» сдвинут на hue 72
 * (не 85), чтобы не уходить в оливку и не спорить с ней.
 *
 * Столешница и бейдж-счётчик НЕ красятся: столешница — это свет (один источник на весь комод
 * склеивает разноцветные ящики в одну мебель), бейдж — интерфейс на объекте, а не объект.
 */

export interface DrawerColorway {
  id: string;
  name: string;
  scene: string; // подложка ячейки
  face: string; // фасад ящика
  frame: string; // рамка фрезеровки
  ground: string; // «земля» под тумбой
  body: string; // корпус
  side: string; // боковая грань
  legs: string; // ножки
  knob: string; // ручка
  cavity: string; // проём открытого ящика
}

/** «Пыльная роза» — байт-в-байт то, что рисовалось до D-99: дефолт не меняется ни на пиксель. */
export const DRAWER_COLORWAYS: DrawerColorway[] = [
  {
    id: 'rose',
    name: 'Пыльная роза',
    scene: '#f3dde4',
    face: '#f4ebef',
    frame: '#e6d5dc',
    ground: '#e2c5cf',
    body: '#d4b1be',
    side: '#c69cac',
    legs: '#bd91a1',
    knob: '#ac7d90',
    cavity: '#a66f85',
  },
  {
    id: 'clay',
    name: 'Терракота',
    scene: '#f9dcd7',
    face: '#f7ebe8',
    frame: '#ecd4d0',
    ground: '#ebc4bd',
    body: '#dfafa7',
    side: '#d39a90',
    legs: '#ca8e84',
    knob: '#ba7a6f',
    cavity: '#b56b5f',
  },
  {
    id: 'honey',
    name: 'Мёд',
    scene: '#eee0d1',
    face: '#f2ece6',
    frame: '#e3d8cb',
    ground: '#dccab5',
    body: '#cdb79d',
    side: '#bea383',
    legs: '#b49877',
    knob: '#a38560',
    cavity: '#9c794c',
  },
  {
    id: 'lavender',
    name: 'Лаванда',
    scene: '#e6dff5',
    face: '#efecf5',
    frame: '#dcd7e8',
    ground: '#d1c8e5',
    body: '#c0b5d8',
    side: '#afa1cb',
    legs: '#a596c2',
    knob: '#9382b2',
    cavity: '#8975ae',
  },
  {
    id: 'denim',
    name: 'Джинса',
    scene: '#d5e4f4',
    face: '#e7eef5',
    frame: '#cedbe7',
    ground: '#bacfe4',
    body: '#a3bdd7',
    side: '#8babca',
    legs: '#7fa0c1',
    knob: '#698eb1',
    cavity: '#5783ac',
  },
  {
    id: 'haze',
    name: 'Дымка',
    scene: '#e6e1e3',
    face: '#efeded',
    frame: '#dcd8da',
    ground: '#d1cbcd',
    body: '#bfb9bb',
    side: '#aea5a9',
    legs: '#a39b9e',
    knob: '#91888c',
    cavity: '#877c81',
  },
  {
    // Единственное отступление от лестницы: корпус и ниже уходят на 12 L* глубже — архетип
    // «тёмный корпус, светлые фасады». Даёт последнюю легко читаемую ось (светлоту), которой
    // приглушённый круг тонов без зелёного не даёт. Риск: в смешанном комоде тяжелее соседей.
    id: 'chestnut',
    name: 'Каштан',
    scene: '#f0dfd3',
    face: '#f3ece7',
    frame: '#e4d7cd',
    ground: '#dfc8b8',
    body: '#af9582',
    side: '#a1826a',
    legs: '#98775f',
    knob: '#88644a',
    cavity: '#815838',
  },
];

export const DEFAULT_COLORWAY_ID = 'rose';

const BY_ID = new Map(DRAWER_COLORWAYS.map((c) => [c.id, c]));

/** Неизвестный id (палитра выросла на другом клиенте) → дефолт: forward-compat, не пустой ящик. */
export function colorwayOf(id: string | null | undefined): DrawerColorway {
  return (id != null ? BY_ID.get(id) : undefined) ?? BY_ID.get(DEFAULT_COLORWAY_ID)!;
}
