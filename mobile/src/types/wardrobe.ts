/** Mirrors backend schemas/wardrobe.py (WardrobeItemRead) + models/enums.py. No shared package —
 * keep in sync when the Pydantic contract changes (CLAUDE.md §1). */

export type WardrobeSourceType = 'OWN' | 'FEED_ITEM';
export type BgStatus = 'PENDING' | 'DONE' | 'FAILED';
export type WardrobeDisplayMode = 'AUTO' | 'ORIGINAL';

/** D-118: утепление вещи — вход погодного подбора. `null` = не распознано, и это рабочее
 * состояние, а не дырка: такая вещь считается по кривой своей ГРУППЫ, ровно как считалась до
 * D-118. Поэтому старые шкафы после выката не поехали. */
export type WardrobeWarmth = 'LIGHT' | 'MID' | 'WARM';

/** D-94: пользовательская «полка» гардероба (GET /wardrobe/categories). */
export interface WardrobeCustomCategory {
  id: number;
  name: string;
}

/** §4.7: ответ `GET /wardrobe/items`. Энвелоп, а не голый массив — счётчики обязаны приезжать с
 * сервера в момент включения пагинации (клиентское сведение из полного массива тогда молча
 * посчитает страницу вместо шкафа). `next_cursor` пока всегда null: место занято, чтобы включение
 * курсора осталось аддитивным и не потребовало третьей правки контракта на наполненных шкафах.
 *
 * `counts.by_group` — СЫРОЙ `group_key`, не бакет: коллапс десяти групп в пятёрку живёт в
 * `lib/wardrobe.collapseToBucket`, и вторая его копия на сервере разъехалась бы с первой. Ключ ""
 * (вещь без группы) сводится в OTHER через `bucketOf` — это он делает `?? 'OTHER'`, тогда как сам
 * `collapseToBucket` на неизвестной строке возвращает null. Подключать эти счётчики к ящикам —
 * только через `bucketOf`, иначе безгруппные вещи тихо выпадут из бирок. */
export interface WardrobePage {
  items: WardrobeItem[];
  total: number;
  /** Против чего считается кап на СВОИ фото (D-66, 50). Общий потолок шкафа — `limits.max_items`. */
  own_total: number;
  counts: {
    /** Вещь на полке в группе НЕ считается (D-94) — Σ by_group + Σ by_category == total. */
    by_group: Record<string, number>;
    by_category: Record<string, number>;
  };
  /** Отсутствуют, если ответ собран из голого массива старого бэка (окно выката D-106). */
  limits?: { max_items: number; max_custom_categories: number };
  next_cursor: string | null;
}

export interface WardrobeItem {
  id: number;
  source_type: WardrobeSourceType;
  item_id: number | null; // provenance (FEED_ITEM); null for OWN
  title: string | null;
  group_key: string | null;
  // D-94: полка ПОВЕРХ тонкой группы. Видимая категория вещи = полка ?? bucketOf(group_key);
  // group_key при этом не теряет 10-групповую точность (примерка/слоты живут на нём).
  custom_category_id: number | null;
  // D-118: утепление. До него шкала знала только группу — свитер и майка обе TOPS и при +30
  // получали одинаковый балл.
  warmth: WardrobeWarmth | null;
  bg_status: BgStatus;
  display_mode: WardrobeDisplayMode;
  has_cutout: boolean; // a real cutout exists → the «Без фона / Оригинал» toggle is live
  photo: string; // effective display URL per display_mode + bg_status
  given_away: boolean; // FEED_ITEM the owner GAVE away → grey + «Отдана» (wardrobe.md §7.4)
}

/** Look slots (D-66), mirrors backend models/enums.py LookSlot. One item per slot EXCEPT ACCESSORY
 * (multiple, capped server-side). D-98: платье уживается с верхом/низом — слоистые образы. */
export type LookSlot =
  | 'TOP'
  | 'BOTTOM'
  | 'DRESS'
  | 'OUTERWEAR'
  | 'FOOTWEAR'
  | 'BAG'
  | 'ACCESSORY';

/** D-119: ручная раскладка вещи на сцене — ДЕЛЬТА к автоматической позе, не абсолют.
 *
 * `dx`/`dy` — доли размера кадра сцены, не пиксели: один и тот же образ рисуется плиткой лукбука,
 * полной сценой композера и карточкой ленты, и в пикселях сдвиг разъехался бы между ними.
 * `scale` — множитель к автоматическому размеру, `deg` — градусы ПОВЕРХ наклона из позы.
 *
 * `layout: null` — вещь руками не двигали. Рисуется ровно как до D-119. */
export interface LookLayout {
  dx: number;
  dy: number;
  scale: number;
  deg: number;
  /** Вынос на передний план тапом. Счётчик, а не флаг: у нескольких вынесенных вещей выше та, у
   *  которой число больше. `null` — вещь не выносили, слой берётся из семантики надевания (D-98). */
  z: number | null;
}

export interface LookItem {
  slot: LookSlot;
  item: WardrobeItem;
  layout: LookLayout | null;
}

/** A saved outfit. Every look mutation returns the full LookRead — the client replaces its copy. */
export interface Look {
  id: number;
  title: string | null;
  items: LookItem[];
  /** D-119: показывать ли силуэт формы под вещами ЭТОГО образа. Свойство образа, а не настройка
   *  приложения: у образа из платья силуэт помогает, у образа из одних аксессуаров мешает. */
  mannequin: boolean;
  /** D-120: этот образ дня уже сохранён к себе. Кнопка тогда говорит «Сохранён», а не предлагает
   *  сохранить ещё раз — молчание и было причиной, по которой люди жали второй раз. */
  saved?: boolean;
  /** Это образ дня, а не собранный человеком. Определяет, какую кнопку показывать внизу
   *  конструктора: обычное сохранение у образа дня мертво по построению и вело бы не туда. */
  daily?: boolean;
  /** §4.1: последний результат примерки цепочкой (presigned на чтении; null — не примеряли).
   * failed_slot != null — кадр частичный: этот слот надеть не вышло. */
  tryon_result_url: string | null;
  tryon_failed_slot: LookSlot | null;
}

/** §3.3: погода в карточке «Сегодня». ФАКТ, а не оценка — балла уместности (0..100) в контракте
 * нет намеренно: это внутренний сигнал ранжирования, а показанный наружу он превращается в
 * псевдообъективную оценку вкуса, для которой у нас нет данных (сигнал есть только на уровне
 * группы вещей: свитер и майка обе TOPS). */
/** §3.3: погода в карточке «Сегодня». ФАКТ, а не оценка — балла уместности (0..100) в контракте
 * нет намеренно: это внутренний сигнал ранжирования, а показанный наружу он превращается в
 * псевдообъективную оценку вкуса. */
export interface DailyWeather {
  temp_c: number;
  feels_like_c: number;
  condition: string;
}

/** §3.3: готовая фигура в выборе модели. `url` публичный и постоянный — это наш сток, не ПД. */
export interface ModelPreset {
  id: string;
  label: string;
  url: string;
}

/** На ком рендерятся карточки образа дня.
 *
 * `chosen_url` пуст — человек ещё не выбирал, и до выбора карточки на теле не рендерятся: это и
 * экономит деньги (платим только за тех, кто дошёл до шага), и честнее — показывать чужую фигуру,
 * которую не выбирали, незачем. */
export interface TryOnModel {
  presets: ModelPreset[];
  chosen_preset_id: string | null;
  chosen_url: string | null;
  /** §3.3: иллюстрации инструкции «Как сфотографироваться» из публичного бакета (`guide/`).
   *  Опционально в типе, хотя сервер отдаёт всегда: сборки, разошедшиеся до этой правки бэка,
   *  поля не получат, и обязательность уронила бы им экран выбора модели. */
  photo_guide?: { good_url: string; bad_url: string };
}

/** Образ дня = образ плюс, когда есть что сказать, погодная оговорка.
 *
 * `weather_note` приходит ТОЛЬКО у запасных вариантов — образов, показанных когда по погоде
 * собрать было не из чего. У остальных его нет, и карточка молчит: постоянное «по погоде» под
 * каждой карточкой — шум, а не информация.
 *
 * Это вердикт про СЕГОДНЯ («будет прохладно»), а не диапазон уместности. Диапазон пробовали и
 * сняли 2026-08-25: он пересечение кривых групп, и осмысленным не бывает — при мягком пороге
 * растягивается от осени до лета, при жёстком схлопывается в два градуса. */
/** Как образ соотносится с погодой ПРЯМО СЕЙЧАС.
 *
 * Подбор делается один раз, на первом входе за сутки, а этот бадж пересчитывается на каждом
 * открытии — он и есть ответ на «а сейчас-то что». Тон приходит отдельно от текста: красить
 * подпись разбором строки на клиенте значит однажды перекрасить не то. */
export interface WeatherBadge {
  tone: 'ok' | 'cold' | 'hot' | 'wet';
  text: string;
}

export interface DailyLook extends Look {
  /** Есть всегда, когда известна погода. Отсутствует только если провайдер погоды молчит. */
  weather_badge?: WeatherBadge | null;
  /** Прежняя оговорка. Оставлена, пока живы сборки, не знающие про бадж. */
  weather_note?: string | null;
}

/** §3.3 «Образ дня»: что надеть сегодня из того, что уже в шкафу.
 *
 * ПУСТОЙ `looks` — НЕ ошибка и не повод рисовать стену. Либо шкаф не набирает скелет (тогда
 * `missing_groups` называет недостающие группы, и экран приглашает добавить конкретно её), либо
 * всё, что есть, отсеяла погода. Различать эти два случая обязательно: первый лечится одной
 * вещью, второй не лечится ничем и означает «сегодня из твоего нечего собрать». */
export interface DailySlate {
  date: string;
  looks: DailyLook[];
  /** Каких групп не хватает. Приходит БЕЗ учёта погоды: приглашение «добавь низ» не должно
   * меняться от того, что сегодня дождь. */
  missing_groups: string[];
  weather: DailyWeather | null;
  /** D-121: сегодняшнее предложение есть, но человек убрал его из ленты. Отличается от пустого
   *  `looks` по причине: там показывать нечего, здесь — не показываем по просьбе. Без этого
   *  человеку с полным шкафом сразу после его же действия сказали бы «в шкафу нет ничего
   *  подходящего под такую погоду», то есть неправду. */
  hidden?: boolean;
  /** D-120: показать полноэкранный экран «образ на сегодня готов». Решает СЕРВЕР: условий четыре
   *  (есть образ, кадр дошёл, сегодня ещё не показывали, согласие есть), и вторая их копия здесь
   *  разъехалась бы с первой. */
  reveal?: boolean;
}

/** Mirrors backend LookTryOnAccepted (§4.1): the 202 on chain start. Progress and the result
 * arrive over WS (`look:tryon_step` → `look:tryon_done`/`_partial`/`_failed`). */
export interface LookTryOnAccepted {
  steps: LookSlot[]; // порядок проходов (от тела наружу)
  total: number;
  promo: boolean; // промо-запуск — бесплатный, счётчик не тратится
  free_looks_left: number; // ДО этого запуска (списание — только по успеху, в воркере)
}
