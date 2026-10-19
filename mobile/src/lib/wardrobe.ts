/**
 * Wardrobe (D-66) client helpers: the feature flag + the OWN category mapping.
 *
 * Flag mirrors the server WARDROBE_ENABLED (staged rollout). EXPO_PUBLIC_* is inlined at bundle
 * time — set EXPO_PUBLIC_WARDROBE_ENABLED=1 in mobile/.env and restart Metro with `-c`. When off,
 * the entry row + «В гардероб» action stay hidden (the backend routes 404 anyway).
 */
import type { FavoriteEntry, FavoriteState } from '../types/favorite';
import type { LookSlot } from '../types/wardrobe';

export const WARDROBE_ENABLED = process.env.EXPO_PUBLIC_WARDROBE_ENABLED === '1';

/**
 * Чем кончился запрос к `/wardrobe/*`, если данных он не принёс.
 *
 * До этого различия все три беды носили одну одежду — «не получилось, повторить», — и двум из них
 * она врала. Повтор лечит только первую; двум остальным он не поможет ни сейчас, ни завтра, а
 * кнопка при этом зовёт жать её по кругу.
 */
export type WardrobeFetchFailure =
  /** Сеть моргнула, таймаут, 5xx. Повтор — ровно то, что тут стоит предложить. */
  | 'transient'
  /** 403: аккаунт под ограничением (D-22). Часть ручек гардероба стоит за `ActiveUser` — они
   *  платят за цепочку к зарубежному провайдеру, — и забаненному отвечают отказом. Сам собой он
   *  не пройдёт: звать повторить значит гонять человека по кругу отказа. */
  | 'blocked'
  /** 404: ручки на сервере нет. Либо флаг гардероба на бэке выключен (роутер `/wardrobe/*`
   *  отвечает 404 целиком и читает флаг живьём), либо бэкенд просто старше приехавшего OTA —
   *  обновление JS доезжает до людей раньше деплоя, и это норма, а не авария. Про человека и его
   *  шкаф это не говорит вообще ничего, поэтому и показывать ему тут нечего. */
  | 'absent';

/**
 * Код ответа → что с этим делать. Отдельной функцией, потому что решение одно на все поверхности
 * гардероба: и лента образов, и строка фигуры в профиле упираются в те же 403 и 404.
 *
 * `status === 0` — транспортный отказ `api()` (сеть, таймаут), он же дефолт для всего незнакомого:
 * предложить повтор там, где он не поможет, стоит человеку минуты, а промолчать там, где он бы
 * помог, стоит входа в фичу.
 */
export function wardrobeFetchFailure(status: number): WardrobeFetchFailure {
  if (status === 403) return 'blocked';
  if (status === 404) return 'absent';
  return 'transient';
}

/** The coarse buckets a user tags an OWN garment with + browses by (wardrobe.md §7.5). Order = row
 * order in the picker. The clothing buckets reuse real moderator group keys so the fit-gate / fashn
 * category already understand them; OTHER is a deliberate sentinel (grab-bag, never one of the 10
 * groups). «Платья» is split out of OTHER (owner) — for a female-skew audience dresses are an
 * emotionally-salient category and OTHER would otherwise become the largest bucket.
 *
 * OUTERWEAR добавлена 2026-08-25 (owner). До этого её тут не было, и верхняя одежда схлопывалась в
 * «Верх» — а вместе с ней схлопывался и `group_key` в БД. Погодная сортировка (D-116) ключуется на
 * `group_key`: кривая OUTERWEAR даёт при +35 пять баллов, кривая TOPS — 66. То есть пуховик,
 * отмеченный руками, оставался уместным в жару, и §5 п.1 («кардиган при +30») воспроизводился не
 * ошибкой фильтра, а дырой в таксономии ВВОДА. Никакой точностью таблицы порогов это не лечится. */
export const WARDROBE_BUCKETS = [
  'TOPS',
  'OUTERWEAR',
  'BOTTOMS',
  'DRESSES',
  'FOOTWEAR',
  'OTHER',
] as const;
export type WardrobeBucket = (typeof WARDROBE_BUCKETS)[number];

/** D-94: бакеты, которые предлагает ПИКЕР категории (owner 2026-08-15: «всего 4, без Другое») —
 * OTHER остаётся внутренним sentinel'ом: в него падает промах детекта, но выбрать его руками
 * нельзя; вместо него юзер заводит свою «полку». Фильтр-бирка «Другое» показывается только при
 * count > 0. */
export const WARDROBE_PICKER_BUCKETS = [
  'TOPS',
  // Сразу за «Верхом» намеренно: именно туда люди тянулись за пальто, пока своей строки не было.
  'OUTERWEAR',
  'BOTTOMS',
  'DRESSES',
  'FOOTWEAR',
] as const;
export type WardrobePickerBucket = (typeof WARDROBE_PICKER_BUCKETS)[number];

export const BUCKET_LABEL: Record<WardrobeBucket, string> = {
  TOPS: 'Верх',
  OUTERWEAR: 'Верхняя одежда',
  BOTTOMS: 'Низ',
  DRESSES: 'Платья',
  FOOTWEAR: 'Обувь',
  OTHER: 'Другое',
};

/**
 * Collapse a D-67 auto-detected group (one of the 10 moderator groups) to a browse/tag bucket, both
 * to PRE-SELECT the picker row AND to bin a garment into a wardrobe filter-tag. The stored group_key
 * keeps the fine 10-value when auto-detect is confident (so swimwear keeps its real identity for
 * look slots + try-on) — picking a row by hand overrides it down to the coarse bucket.
 * Unknown/absent → null (callers default to OTHER via `bucketOf`).
 *
 * ⚠️ Этот override и есть то место, где данные портятся АКТИВНО: зрение распознало пуховик как
 * OUTERWEAR, человек открыл список уточнить — и правильный ответ затирается выбранной строкой.
 * Пока строки «Верхняя одежда» не существовало, затиралось в TOPS всегда. Поэтому список обязан
 * покрывать все группы, которые двигают погодную оценку; новая группа без своей строки здесь =
 * тихая порча group_key (см. комментарий у WARDROBE_BUCKETS).
 */
export function collapseToBucket(group: string | null | undefined): WardrobeBucket | null {
  switch (group) {
    case 'TOPS':
      return 'TOPS';
    case 'OUTERWEAR':
      return 'OUTERWEAR';
    case 'BOTTOMS':
      return 'BOTTOMS';
    case 'DRESSES':
      return 'DRESSES';
    case 'FOOTWEAR':
      return 'FOOTWEAR';
    case 'BAGS':
    case 'ACCESSORIES':
    case 'UNDERWEAR_HOME':
    case 'SWIMWEAR':
    case 'KIDS':
      return 'OTHER';
    default:
      return null;
  }
}

/** The wardrobe bucket a garment falls into BY ITS GROUP. `?? 'OTHER'` is REQUIRED — collapseToBucket
 * returns null for a null/legacy/unknown group_key, and those garments must still land somewhere.
 * D-94: это только «групповая» половина категории — видимая категория вещи = кастомная полка
 * (custom_category_id) ?? этот бакет. Σ бакетов больше НЕ равна total: вещи на полках считаются
 * на полках, а бирка «Другое» скрыта при нуле — это осознанный слом старого инварианта, не баг. */
export function bucketOf(item: { group_key: string | null }): WardrobeBucket {
  return collapseToBucket(item.group_key) ?? 'OTHER';
}

/** D-96 (композер = шкафы юзера): производный боди-слот вещи из её group_key (нейродетект).
 * Композер больше не спрашивает слот у юзера — рулетки строятся из шкафов комода, слот выводится
 * отсюда. Ненадеваемое (сумки/аксессуары/бельё/купальники/детское/нераспознанное) — ACCESSORY:
 * в цепочку примерки не идёт (KIDS — owner-запрет D-57). BAGS тоже ACCESSORY, не BAG: серверный
 * BAG — одиночный слот, а ACCESSORY — открытый (мультивыбор до капа); сцена рисует их вместе.
 * Сама fashn-категория tryon-max определяется по фото — слот нужен порядку цепочки и откату v1.6. */
export function derivedSlot(group: string | null | undefined): LookSlot {
  switch (group) {
    case 'TOPS':
      return 'TOP';
    case 'OUTERWEAR':
      return 'OUTERWEAR';
    case 'BOTTOMS':
      return 'BOTTOM';
    case 'DRESSES':
      return 'DRESS';
    case 'FOOTWEAR':
      return 'FOOTWEAR';
    default:
      return 'ACCESSORY';
  }
}

/** Зеркало серверного `look_tryon._CHAIN_ORDER` — порядок шагов примерки «от тела наружу».
 * ДЕРЖАТЬ В СИНХРОНЕ с бэком: превью шагов в шторке примерки строится здесь, а исполняет их
 * воркер по своему списку; разъезд = юзеру показали не тот порядок (BA-гейт D-98).
 * D-98: DRESS ПОСЛЕ TOP — платье надевается поверх верха/низа.
 * SWAP 2.0, волна 0 (07-wave0-spec §2.1): обувь из цепочки вынесена — шаг обуви стоил вызов fashn
 * и почти не читался на кадре. Обувь в образе остаётся, просто не рисуется на ней. */
export const TRYON_CHAIN_ORDER: readonly LookSlot[] = ['BOTTOM', 'TOP', 'DRESS', 'OUTERWEAR'];

/** Зеркало серверного `wardrobe_tryon_chain_max_garments` (config.py) — сервер авторитетен
 * (422 look_tryon_too_many), клиент лишь предупреждает заранее, чтобы тап по «Примерить» не
 * упирался в отказ. Волна 0 SWAP 2.0: 4 → 3 вместе с выносом обуви из цепочки. */
export const TRYON_CHAIN_MAX = 3;

/** Надеваемые слоты конструктора образа: шкафы с ними идут рулетками, а не чипами (§4.1).
 * Не путать с цепочкой примерки: с волны 0 SWAP 2.0 обувь в ней не рисуется (CHAIN_ORDER в
 * LookComposerScreen), а в конструкторе остаётся надеваемой вещью образа. */
export const WEARABLE_SLOTS: ReadonlySet<LookSlot> = new Set<LookSlot>([
  'TOP',
  'BOTTOM',
  'DRESS',
  'OUTERWEAR',
  'FOOTWEAR',
]);

/** §4.1 примерка образа: имена НАДЕВАЕМЫХ слотов, как их называет цепочка. OUTERWEAR — «верхний
 * слой» намеренно: склоняется чисто во всех фразах примерки («надеваем верхний слой»), в отличие
 * от «верхней одежды». Сами шаги и их порядок присылает сервер (LookTryOnAccepted.steps / WS). */
export const TRYON_SLOT_LABEL: Record<string, string> = {
  TOP: 'Верх',
  BOTTOM: 'Низ',
  DRESS: 'Платье',
  OUTERWEAR: 'Верхний слой',
  // Была в цепочке с 2026-07-24 по волну 0 SWAP 2.0; имя держим для шагов, принятых до выката.
  FOOTWEAR: 'Обувь',
};

export function tryonSlotLabel(slot: string): string {
  return TRYON_SLOT_LABEL[slot] ?? slot;
}

/** §3.3: одна строка о том, НА КОМ сейчас показываем образы — подпись под входом в выбор фигуры.
 *
 * Вынесена в функцию, а не написана тернарником в разметке, ровно из-за третьего случая. «Фигура
 * не выбрана» — это НЕ «ничего не показываем»: сервер в этом случае всё равно рисует образ дня, на
 * средней фигуре (`tryon_model.resolve_or_default`, owner 2026-08-26). То есть человек уже видит
 * чужое тело и не понимает, откуда оно взялось. Промолчать — оставить его с этим вопросом,
 * написать «выбрана средняя» — соврать, что он выбирал.
 *
 * Слово «Пока» в третьей строке несёт D-123: выбор фигуры сработает не сейчас, а со следующего
 * образа — сегодняшний кадр смена фигуры не перерисовывает.
 *
 * Размера фигуры (XS…XL) в строке нет НИКОГДА, хотя `ModelPreset.label` его знает: сказать про
 * СЕБЯ «я L» — самооценка тела, и в подписи к настройке она неуместна ещё сильнее, чем в самом
 * выборе, где её уже убрал UX-гейт. Состояние различаем словами и картинкой, не буквой размера.
 *
 * `null` — про модель ещё ничего не известно; зовущий рисует скелетон, а не догадку.
 */
export function tryOnFigureLine(
  model: { chosen_preset_id: string | null; chosen_url: string | null } | null,
): string | null {
  if (model == null) return null;
  if (model.chosen_preset_id != null) return 'Образы показываем на этой фигуре';
  if (model.chosen_url != null) return 'Образы показываем на твоём фото';
  return 'Пока показываем на средней фигуре';
}

// ── Что из «Сохранённого» видно и что можно снапшотить в гардероб ────────────────────────────
// Единая точка правды для ОБОИХ экранов импорта (шторка вещи и сетка избранного) и сразу для
// ТРЁХ решений по одному состоянию: показывать ли плитку, можно ли её тапнуть, что написать на
// плашке. До этого правило было размазано: allow-list здесь + ДВА deny-list'а в
// `ImportFavoritesSheet` (свой `HIDDEN_STATES` и гейт тапа по наличию подписи). Deny-list падает
// ОТКРЫТО: новое состояние с бэка (`charity_pending`) не попадало ни в один список, и плитка
// снова становилась тапаемой и мёртвой — ровно тот баг, который чинили (ревью правок 2026-08-20).
//
// Зеркалит `wardrobe_service.add_feed_item`: бэкенд принимает только ACTIVE-вещь не-владельца,
// а это в терминах избранного ровно `available`. Owner-ветка бэка («свою не-ACTIVE добавить
// нельзя, но видно») отсюда недостижима — самолайк режется на добавлении в избранное.
//
// Таблица ТОТАЛЬНА по `FavoriteState` (`Record<...>`): добавили состояние в union на клиенте —
// сборка падает здесь и заставляет решить про него все три вопроса. Молча «просочиться» новая
// константа не может, поэтому параметры хелперов остаются `string`: по проводу приходит что
// угодно, а union — это лишь вера клиента, и на неё гейт опираться не должен.
interface FavoriteImportRule {
  /** Показывать ли вещь в шторке импорта вообще. */
  readonly listed: boolean;
  /** ALLOW-LIST: можно ли забрать вещь в гардероб. Отдельным полем, а НЕ «раз нет плашки, значит
   * можно»: производное правило означало бы, что подпись держит гейт, и снятие ненужной подписи
   * (у `mine`/`pending` её никто не видит — они не в списке) молча открывало бы тап. */
  readonly importable: boolean;
  /** Почему нельзя, короткой плашкой на плитке; `null` только у забираемого. Слова взяты из
   * бейджей `FavoriteCard`, которые человек уже видит на той же вещи: ничего нового о чужой вещи
   * не раскрываем (H-1 закрывали на бэке, открыть её в UI было бы обидно). */
  readonly blocked: string | null;
}

const FAVORITE_IMPORT: Record<FavoriteState, FavoriteImportRule> = {
  available: { listed: true, importable: true, blocked: null },
  // Ещё могут вернуться — из списка не выкидываем: исчезнувший лайк читается как «приложение
  // потеряло сохранённое». Прячем действие, а не карточку.
  reserved: { listed: true, importable: false, blocked: 'Забронирована' },
  paused: { listed: true, importable: false, blocked: 'Обновляется' },
  gone: { listed: true, importable: false, blocked: 'Уже ушла' },
  // СВОЯ вещь, выложенная на отдачу: гардероб показывал то, что человек раздаёт, и владелец
  // справедливо спросил, зачем оно там, если вещь уходит (owner 2026-08-01).
  mine: { listed: false, importable: false, blocked: 'Твоя вещь' },
  // На модерации — ручка from-feed её отвергнет: мёртвый тап.
  pending: { listed: false, importable: false, blocked: 'На модерации' },
};

/** Состояние, которого клиент не знает (бэк уехал вперёд). Плитку оставляем — лайк не должен
 * пропасть, — но тап закрыт и подпись есть: без подписи плитка выглядела бы добавляемой. */
const UNKNOWN_FAVORITE: FavoriteImportRule = { listed: true, importable: false, blocked: 'Недоступна' };

function favoriteImportRule(state: string): FavoriteImportRule {
  return FAVORITE_IMPORT[state as FavoriteState] ?? UNKNOWN_FAVORITE;
}

/** Можно ли забрать вещь в гардероб. ЕДИНСТВЕННЫЙ гейт тапабельности на обоих экранах: падает
 * ЗАКРЫТО, поэтому неизвестное состояние становится незатапываемым само, без правки клиента. */
export function canImportFavorite(state: string): boolean {
  return favoriteImportRule(state).importable;
}

/**
 * B-83: в каком состоянии приезжает вещь из ЧУЖОГО ПУБЛИЧНОГО ПРОФИЛЯ.
 *
 * У `FeedItem` поля `state` нет вовсе — оно есть только у избранного. Но ручка
 * `GET /users/{id}/items` отдаёт ТОЛЬКО `ACTIVE`-вещи, а ACTIVE в терминах избранного — ровно
 * `available` (тот же перевод, что описан у таблицы выше). Константа, а не `true` прямо в шторке:
 * гейт «что примет from-feed» обязан остаться в ОДНОЙ таблице. Начнёт профиль показывать
 * забронированные — правится эта строка, а не поиск затерявшегося `available: true`.
 */
export const PUBLIC_PROFILE_ITEM_STATE: FavoriteState = 'available';

/**
 * B-89: что шторка импорта показывает В МОМЕНТ ОТКРЫТИЯ — лайкнутое, с кадром и ЕЩЁ НЕ снятое в
 * гардероб.
 *
 * Баг владельца: галочка «добавлено» жила в локальном `Set` шторки и умирала вместе с ней —
 * закрыл, открыл, и вещь снова предлагает себя добавить (тот же корень, что в B-80). Подставить
 * вместо галочки серверный `in_wardrobe` было нельзя: счётчик на кнопке «Готово · N» считает
 * добавления ТЕКУЩЕЙ сессии, и он бы сразу показал «Готово · 12».
 *
 * Поэтому фильтр применяется РОВНО ОДИН РАЗ, к ответу сервера на открытии, а не на каждом
 * рендере. Вещь, добавленная при этой открытой шторке, приехала сюда, когда её в шкафу ещё не
 * было, — значит остаётся на месте с галочкой до закрытия. Счётчик при этом честен, а второе
 * открытие уже не зовёт добавить добавленное.
 *
 * `in_wardrobe !== true`, а не `!in_wardrobe`: поле НЕОБЯЗАТЕЛЬНОЕ (OTA доезжает раньше деплоя
 * бэкенда), и `undefined` значит «сервер не сказал», а не «нет». На таком ответе ведём себя как
 * раньше и не прячем ничего — спрятать лайк по догадке хуже, чем предложить добавить дважды.
 */
export function favoriteImportCandidates<
  T extends { state: string; photos: string[]; in_wardrobe?: boolean },
>(favs: readonly T[]): T[] {
  return favs.filter(
    (f) => isFavoriteImportListed(f.state) && f.photos.length > 0 && f.in_wardrobe !== true,
  );
}

/**
 * Оборотная сторона фильтра: лайкнутое, которое УЖЕ лежит в гардеробе.
 *
 * Нужна ровно для копирайта пустого списка. С фильтром B-89 «пусто» стало значить два разных
 * состояния, и человеку, который всё лайкнутое уже перенёс, фраза «лайкни что-нибудь в ленте»
 * врёт про его же работу (тот же класс ошибки, что «сетевая ошибка выдавалась за нечего отдать»,
 * B-86). Пустой результат тут — честное «лайков нет вовсе».
 */
export function favoriteImportTaken<
  T extends { state: string; photos: string[]; in_wardrobe?: boolean },
>(favs: readonly T[]): T[] {
  return favs.filter(
    (f) => isFavoriteImportListed(f.state) && f.photos.length > 0 && f.in_wardrobe === true,
  );
}

/**
 * Строка «из избранного» для гардероба: вещь Даром ИЛИ товар магазина.
 *
 * Владелец 28.09, сразу после выката Shop: сохранённые товары в гардеробе не появлялись — оба
 * места импорта (шторка «Из понравившегося» и полоса пустого шкафа) читали только `GET /favorites`,
 * то есть одни вещи. Теперь источник — единое избранное (`getFavoriteEntries`), а строки обоих
 * видов приводятся к одной форме, которую понимают `favoriteImportCandidates`/`…Taken` и гейт
 * тапа. Как добавлять, решает `kind`: вещь — `from-feed`, товар — ручка товара.
 *
 * Товар попадает в список, только пока его реально можно положить в шкаф: распроданный бэк не
 * примет (422 `sold_out`), снятый или из выключенного магазина — 404. Плашки для них нет: слова
 * «ушла» и «забронирована» про вещи Даром, а про товар «распродан» честнее просто не предлагать.
 */
export interface FavoriteImportRow {
  /** Уникален между видами: `i:12` / `p:12` (id вещи и товара из разных таблиц). */
  key: string;
  kind: 'item' | 'product';
  id: number;
  title: string;
  photos: string[];
  /** В терминах таблицы импорта (`favoriteImportRule`); товар в продаже — `available`. */
  state: string;
  in_wardrobe?: boolean;
}

export function favoriteImportRows(entries: readonly FavoriteEntry[]): FavoriteImportRow[] {
  const rows: FavoriteImportRow[] = [];
  for (const e of entries) {
    if (e.kind === 'item' && e.item) {
      const it = e.item;
      rows.push({
        key: `i:${it.item_id}`,
        kind: 'item',
        id: it.item_id,
        title: it.title,
        photos: it.photos,
        state: it.state,
        in_wardrobe: it.in_wardrobe,
      });
    } else if (e.kind === 'product' && e.product) {
      const p = e.product;
      if (p.sold_out || p.status !== 'ACTIVE') continue;
      rows.push({
        key: `p:${p.id}`,
        kind: 'product',
        id: p.id,
        title: p.title,
        photos: p.pictures,
        state: 'available',
        in_wardrobe: p.in_wardrobe,
      });
    }
  }
  return rows;
}

/** Показывать ли вещь в шторке импорта (`mine`/`pending` — нет). */
export function isFavoriteImportListed(state: string): boolean {
  return favoriteImportRule(state).listed;
}

/** Почему вещь нельзя забрать — короткой плашкой на плитке; `null` = можно забрать. ТОЛЬКО
 * подпись: гейт тапа берётся из `canImportFavorite`. Что эти двое не разъехались по строкам
 * таблицы, проверяет тест — иначе вернётся либо мёртвый тап, либо плашка с работающей кнопкой. */
export function favoriteBlockedLabel(state: string): string | null {
  return favoriteImportRule(state).blocked;
}
