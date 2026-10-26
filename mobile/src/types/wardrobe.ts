/** Mirrors backend schemas/wardrobe.py (WardrobeItemRead) + models/enums.py. No shared package —
 * keep in sync when the Pydantic contract changes (CLAUDE.md §1). */
import type { ShopProductCard } from './shop';

/**
 * Откуда в шкафу взялся кадр (`models/enums.WardrobeSourceType`).
 *
 * `SHOP_PRODUCT` (D-0.47, владелец 22.09) — товар магазина, занесённый ДО покупки: «смотришь, как
 * вещь вписывается». Вещи на руках нет, но примерять и класть в образы можно.
 */
export type WardrobeSourceType = 'OWN' | 'SHOP_PRODUCT';

/**
 * D-0.47: живая карточка товара, из которого снята вещь шкафа.
 *
 * Рядом со снимком, а не вместо него: название и фото в шкафу застыли на момент добавления, а
 * цена и наличие обязаны быть сегодняшними — иначе ссылка в магазин вела бы за товаром по
 * вчерашней цене. `undefined`/`null` — карточки в каталоге больше нет (снятие фида её унесло) либо
 * ответил бэк, который про поле ещё не знает: вещь при этом живёт дальше, просто без цены.
 */
export interface WardrobeShopProduct {
  id: number;
  title: string;
  price: number;
  store_name: string;
  /** Товар ещё можно купить (ACTIVE + магазин включён). `false` — метку оставляем, ссылку гасим:
   *  вести человека за распроданным незачем. */
  available: boolean;
}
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
  /** Число СВОИХ вещей во всём шкафу. D-142: считается сервером по всему шкафу, а не по
   *  отданной странице — иначе на страницах показывал бы размер страницы. */
  own_total: number;
  /** Свои вещи БЕЗ уже отданных. По НЕМУ считаются пороги экрана: отданная вещь остаётся в шкафу
   *  историей, но разбирать её больше нечего. `undefined` — старый бэк (окно выката). */
  own_live_total?: number;
  /** D-0.47: сколько в шкафу товаров магазина. `total` складывается из трёх разных вещей — свои,
   *  чужие из избранного, товары, — и «наполненность шкафа» по нему росла бы от карточек, которые
   *  человек даже не купил. `undefined` — старый бэк; тогда считаем по загруженным строкам. */
  shop_total?: number;
  counts: {
    /** Вещь на полке в группе НЕ считается (D-94) — Σ by_group + Σ by_category == total. */
    by_group: Record<string, number>;
    by_category: Record<string, number>;
  };
  /** Отсутствуют, если ответ собран из голого массива старого бэка (окно выката D-106).
   *  D-142: `max_items` снят вместе с потолком размера шкафа — числа, которое ничего не
   *  ограничивает, в контракте быть не должно. */
  limits?: { max_custom_categories: number };
  /** id последней вещи страницы (keyset). Непустой ровно тогда, когда просили `limit`. */
  next_cursor: string | null;
}

export interface WardrobeItem {
  id: number;
  source_type: WardrobeSourceType;
  /** D-0.47: провенанс товара магазина (SHOP_PRODUCT). `null` у OWN и у вещи, чей товар
   *  уехал из каталога (FK на SET NULL) — сама вещь при этом остаётся. Необязательное в зеркале:
   *  OTA доезжает раньше деплоя бэка. */
  shop_product_id?: number | null;
  /** D-0.47: сегодняшняя цена и наличие того самого товара. Заполняется на списке шкафа и правках
   *  вещи; в составе ОБРАЗА остаётся пустым — там
   *  цена магазина не нужна, а лишний запрос на горячем ежедневном пути. */
  shop_product?: WardrobeShopProduct | null;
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
  /** Шкаф 2.0 (волна 2, 11д): «Подобрать к ней в магазинах»; только у своих вещей. */
  pair?: WardrobePair | null;
  /** Слово категории («свитер») для строки «Категория · Свитер · верх». */
  category_word?: string | null;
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
  /** Это образ дня, а не собранный человеком. Определяет, какую кнопку показывать внизу
   *  конструктора: обычное сохранение у образа дня мертво по построению и вело бы не туда. */
  daily?: boolean;
  /** B-77 этап 2 / §5 п.1: образ собран МИМО погоды (аварийный ослабленный проход подбора).
   *  Клиент обязан подписать такой образ сам и НЕЗАВИСИМО от баджа: бадж пересчитывается по
   *  текущей погоде и у образа, собранного мимо неё, может честно молчать «в этом норм» — тогда
   *  подпись держится только на этом флаге. В базовом типе, а не только у образа дня: флаг
   *  переживает сохранение копии в «Мои образы». Опционально — сборки старого бэка поля не шлют. */
  off_weather?: boolean;
  /** §4.1: последний результат примерки цепочкой (presigned на чтении; null — не примеряли).
   * failed_slot != null — кадр частичный: этот слот надеть не вышло. */
  tryon_result_url: string | null;
  tryon_failed_slot: LookSlot | null;
  // SWAP 2.0, волна 2 (`11-wave2-spec.md` 1.3). Необязательные: старый бэк их не шлёт.
  kind?: string;
  reaction?: string | null;
  /** `liked` — копия «Нравится» («Понравился 21 октября»), `built` — собран ею («Собран …»). */
  /** `tryon` — фоновая примерка вещи (волна 3): на полке — «Примерка 21 октября». */
  origin?: 'liked' | 'built' | 'tryon' | null;
  liked_kind?: string | null;
  liked_at?: string | null;
  created_at?: string | null;
  /** Знак сумки на полке: в образе есть вещь магазина. */
  has_shop?: boolean;
  /** `tryon` — кадр на ней, `flat` — раскладка вещей пэкшотами. */
  frame?: 'tryon' | 'flat';
  /** Карточка образа (C15): «Не хватает: обувь · в магазинах». Только в `GET /wardrobe/looks/{id}`. */
  missing?: LookMissing | null;
}

/** Зеркало `LookMissingRead`: слот, которого нет в образе, и лента 13к с опорой на её вещь. */
export interface LookMissing {
  group_key: string;
  title: string;
  where: string;
  query: string;
  anchor_id: number;
  anchor_photo: string | null;
}

export interface WardrobePair {
  groups: string[];
  /** «Низ и обувь к этому свитеру». */
  line: string;
  /** «Низ и обувь к свитеру» — шапка ленты. */
  title: string;
  /** «К твоему свитеру» — строка на карточках выдачи. */
  reason: string;
}

/** `GET /wardrobe/home` (волна 2, шаг 2): состояние экрана Шкафа 2.0. */
export interface WardrobeHome {
  stage: 'empty' | 'few' | 'full';
  looks_total: number;
  own_count: number;
  shop_count: number;
  ladder: WardrobeLadder | null;
  missing: WardrobeMissing | null;
  first_slots: WardrobeFirstSlot[] | null;
}

export interface WardrobeLadder {
  items: WardrobeItem[];
  need: number;
  title: string;
  missing_line: string | null;
}

export interface WardrobeFirstSlot {
  group_key: string;
  label: string;
  item: WardrobeItem | null;
}

export interface WardrobeMissing {
  anchor: WardrobeItem;
  product: ShopProductCard;
  group_key: string;
  title: string;
  where: string;
  /** Шапка ленты 13к: «Сумка к пальто». */
  query: string;
  /** Строка на карточках 13к: «К твоему пальто» · «её не хватало». */
  reason_title: string;
  reason_sub: string;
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

/** Mirrors backend LookTryOnAccepted (§4.1): the 202 on chain start. Progress and the result
 * arrive over WS (`look:tryon_step` → `look:tryon_done`/`_partial`/`_failed`). */
export interface LookTryOnAccepted {
  steps: LookSlot[]; // порядок проходов (от тела наружу)
  total: number;
  promo: boolean; // промо-запуск — бесплатный, счётчик не тратится
  free_looks_left: number; // ДО этого запуска (списание — только по успеху, в воркере)
}
