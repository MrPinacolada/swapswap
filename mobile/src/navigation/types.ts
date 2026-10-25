import type { AccessParams } from '../lib/access';
import type { NavigatorScreenParams } from '@react-navigation/native';

import type { ProductOpenSource } from '../lib/funnelEvents';
import type { Deal } from '../types/deal';
import type { LegalSlug } from '../types/legal';
import type { PostLookSource, ShopOutEntry, ShopWardrobeEntry } from '../types/shopApi';
import type { CollageReason, CollageTrigger } from '../types/style';
import type { StylistContext } from '../types/stylist';

/** Откуда открыта Нить — `client:stylist_open{entry}` (волна 4, 6.6). */
export type StylistEntry = 'style' | 'today' | 'item' | 'push' | 'profile';

export type RootStackParamList = {
  // B-07: shown while the session is restored from the persisted refresh token on cold start.
  Splash: undefined;
  Phone: undefined;
  // D-11: channel — копия экрана кода (voice = «продиктуем код», flashcall = «последние 6 цифр»).
  Code: {
    phone: string;
    devCode: string | null;
    resendIn?: number;
    // 'sms_failed' — код НЕ ушёл: провайдер был недоступен (инцидент 18.08). Экран открывается
    // сразу с телеграм-выходом, без тридцатисекундного ожидания звонка, которого не будет.
    channel?: 'voice' | 'flashcall' | 'dev' | 'sms_failed';
  };
  LegalDoc: { slug: LegalSlug };
  // B-08: consent is a post-login gate now (shown only while consent_required), not pre-login.
  ConsentGate: undefined;
  Onboarding: undefined;
  // SWAP 2.0 (`08-wave1-spec.md` §2, §6): вход своим стеком, возобновление по `GET /onboarding/state`.
  Onboarding2: undefined;
  // SWAP 2.0: профиль открывается аватаром из шапки «Сегодня», вкладки у него нет.
  Me: undefined;
  // Волна 7: «Данные и приватность» и «Документы» профиля 2.0.
  Privacy2: undefined;
  ProfileDocs: undefined;
  // B-12: nested params so a pushed screen (e.g. «Мои вещи» empty-state) can pop back and select a tab.
  Tabs: NavigatorScreenParams<TabParamList>;
  DealChat: { deal: Deal };
  // Примерка favorites-2026-09-15 §4в (`lib/favoritesLayout.ts`): сделки ушли из сегмента
  // «Избранного» на свой стек-экран «Свопы» с ‹ назад; в «Избранном» от них остался лоток.
  Swaps: undefined;
  // B-12: «Мои вещи» is a drill-in pushed from Профиль (with a ‹ back); «Загрузить» merged into the
  // «Отдать» tab itself (a normal tab, not a pushed screen), so it isn't a root route.
  MyItems: undefined;
  // D-114: правка вещи. ТОТ ЖЕ экран, что и загрузка, но отдельным роутом в стеке, а не
  // тем же смонтированным инстансом таба «Отдать»: иначе открытая правка молча затирала бы
  // недописанный черновик НОВОЙ вещи, и человек терял бы её без единой ошибки на экране.
  EditItem: { itemId: number };
  /**
   * Мост «шкаф → лента» (вариант A «Витрина», FR-1): черновик отдачи, предзаполненный вещью из
   * гардероба. ТОТ ЖЕ `UploadItemScreen`, но отдельным роутом — по той же причине, что и
   * `EditItem`: параметр таба «Отдать» молча затёр бы недописанную вещь, и человек потерял бы её
   * без единой ошибки на экране (см. шапку `UploadItemScreen`).
   *
   * `queue` — остальные вещи стопки «отдаю» из сессии разбора: закончив одну карточку, экран
   * открывает следующую сам. Только id: параметры роута обязаны переживать сериализацию, а вещь
   * всё равно перечитывается с сервера (её мог поправить другой экран).
   */
  WardrobeGive: {
    wardrobeItemId: number;
    queue?: number[];
    /** D-142: откуда пришли — из разбора или из шторки вещи. Едет в аналитику публикации, чтобы
     *  конец воронки разбора отличался от обычной отдачи из шкафа. */
    source?: 'sort' | 'sheet';
  };
  /**
   * Сессия разбора («Витрина», §5) — полноэкранная колода поверх табов.
   *
   * Роутом стека, а не нативным `<Modal>`: тап по карточке обязан открывать шторку вещи, а
   * `BottomSheetModal` рисуется порталом рядом с `NavigationContainer` — то есть ПОД любым
   * нативным Modal'ом. Из стекового экрана шторка работает как везде.
   */
  WardrobeSort: undefined;
  // #41: another participant's public profile (opened from the accept-card / deal partner sheet).
  PublicProfile: { userId: number };
  // Play-P0 (D-63): список блокировок с «Разблокировать» (drill-in из Профиля).
  BlockedUsers: undefined;
  // D-72: «Написать нам» — история своих обращений и ответы команды (drill-in из Профиля).
  // Обращений ещё нет — экран сам показывает форму, отдельный маршрут для этого не нужен.
  Feedback: undefined;
  // D-72: «Написать ещё» — та же форма отдельным пушем поверх списка обращений.
  FeedbackCompose: undefined;
  // D-66 слайс-2: сохранённые образы (drill-in из гардероба).
  Looks: undefined;
  // SWAP 2.0, волна 2: карточка образа (11г) и «Все образы» (11в) Шкафа 2.0.
  LookCard2: { lookId: number };
  AllLooks2: undefined;
  // SWAP 2.0, волна 3 (`14-wave3-spec.md` 1.7): дата или знак (Z1, Z1′, Z1а). Начальная дата —
  // «Изменить дату» с карты; в режиме знака — пусто. `then` — куда после «Готово».
  StarsDate:
    | { day?: number | null; month?: number | null; year?: number | null; then?: 'card' | 'back' }
    | undefined;
  // Z1″ «Венера на границе»: дата уже сохранена, нужна для текстов выбора.
  StarsBoundary: { day: number; month: number; year: number; then?: 'card' | 'back' };
  // Z2 / Z2а / Z2б: карта знака.
  StarsCard: { from?: 'tab' | 'after_set' } | undefined;
  // Мудборд (`14-wave3-spec.md` 2.3–2.8): колода и вопросы. `refine` — «Ещё 4 доски» из «Уточнить».
  /** `avoid` — из «Что учитываю»: сразу шаг слов и «не хочу», «Готово» — назад. */
  /** `phrase` (волна 5) — M9 «Своя фраза»: одна ассоциация до 60 знаков. */
  Mood: { refine?: 'boards' | 'plant' | 'place' | 'avoid' | 'phrase' } | undefined;
  // M11 «Твой мудборд»: коллаж, реакции, «Нарисовать иначе», «Уточнить», жалоба, сброс.
  MoodResult: undefined;
  // Волна 5: M10⁰ «Нарисовать с тобой?» — согласие на её фото. `then: 'back'` — переключатель на
  // M11 (решение и назад), иначе после решения сборка.
  MoodConsent: { trigger?: CollageTrigger; reason?: CollageReason | null; then?: 'build' | 'back' } | undefined;
  // M10/M10′/M12: сборка коллажа — поставить (`reqId`) или смотреть идущую (`buildId`).
  MoodBuild: { buildId: number } | { trigger: CollageTrigger; reason: CollageReason | null; reqId: string };
  // M11г / Z4: картинка для сторис.
  MoodShare: { kind: 'mood' | 'stars' };
  // Волна 6: доступ на 30 дней — на Android оплата (A1), на iOS экран бота (I1). `photo` — её образ
  // на ней для кадра сверху (с «Сегодня»); нет — экран без картинки.
  Access: AccessParams;
  // 10г «Что учитываю в образах».
  StyleExplain: undefined;
  // Волна 4: Нить. `context` — вопрос про образ дня или свою вещь (полоса над полем, 12з / 12ж).
  Stylist: { entry: StylistEntry; context?: StylistContext } | undefined;
  // Образ Нити крупно (тап по плитке ответа).
  StylistLook: { answerId: number; n: number };
  // D-66 слайс-2: конструктор образа (рулетки-«пейлайны» + flat-lay-сцена). lookId отсутствует =
  // draft-режим: лук создаётся на сервере лениво, при первом размещении/имени (Ателье-редизайн).
  // prefillItemId (D-107, §3.7): вход «Собрать образ с этой вещью» из шторки вещи — драфт
  // открывается с этой вещью, уже положенной в её шкаф. Взаимоисключающ с lookId по смыслу:
  // у существующего лука состав приходит с сервера, досеивать его нечем.
  LookComposer: {
    lookId?: number;
    prefillItemId?: number;
    /** Сразу открыть примерку (карточка образа в ленте Shop, 05.10: «Примерить в гардеробе»). */
    autoTryOn?: boolean;
  };
  // D-49: an admin-published offline-swap announcement (opened from the overlay / Feed banner).
  EventDetail: { eventId: number };
  // D-0.36 (SWAP Shop, за `SHOP_FEED`): экран товара (кадр 12) из колоды / сетки магазина /
  // избранного. `saved` — знает ли открывший, что товар уже в сохранённых (ручка карточки этого
  // не отдаёт): из колоды нет, из избранного да. Имена роутов = серверный allowlist экранов.
  // `from` — откуда экран открыт; уезжает с «В гардероб» как `entry` (D-0.47, хвост 23.09).
  // `source` — откуда открыт, для `client:product_open` (аналитика v2, волна 2). Обязателен:
  // переход без него тайпчек не пропустит. Словарь шире `from` (пуш, образ, поиск, Kids), а
  // `entry` бэк проверяет по своему, поэтому это два параметра, а не один.
  ShopProduct: {
    id: number;
    saved?: boolean;
    /** Волна 2: на сколько подешевело с сохранения (из «Из магазинов»), для строки под ценой. */
    drop?: number | null;
    from?: ShopWardrobeEntry;
    source: ProductOpenSource;
    /** Метка ухода в магазин, когда вход точнее `source` (слот «Сегодня», лента с опорой). */
    outEntry?: ShopOutEntry;
  };
  // D-0.36: экран магазина (кадр 14) в грамматике публичного профиля (D-0.23).
  ShopStore: { id: number };
  // Образ из пуша «Новый образ» (владелец 07.10, холст кадр 11); образ сервер собирает заново.
  // С `publicId` — образ из поста в Telegram-канале (D-175, tg-autopost §6.4): снимок по id,
  // шапка «Образ из канала». `source` — откуда открыт, для `client:post_look_open`.
  ShopLook: { publicId?: string; source?: PostLookSource } | undefined;
};

/** Segments of the «Избранное» screen. B-35: the selected segment lives in the deals store so the
 * incoming-request toast can jump to «Сделки»; this is the shared type for it. */
export type FavSegment = 'saved' | 'deals' | 'missed';

export type TabParamList = {
  Feed: undefined;
  Favorites: undefined;
  // B-12: «Отдать» — экран загрузки живёт табом (а не пушем): мгновенное переключение, без «назад»,
  // бар на месте. D-92-амендмент: слот ПОВЫШЕН до кнопки-действия (`tabBarButton`), но роут остался
  // обычным табом — иначе сломался бы `navigate('Give')` из ленты (конец колоды, demand→supply).
  Give: undefined;
  // D-92-амендмент: гардероб переехал из корневого стека в бар (Лента · Избранное · [＋] · Гардероб ·
  // Профиль). Рендерится условно по `WARDROBE_ENABLED` — при выключенном флаге бар четырёхслотовый.
  // `addSeq` — запрос «открой шторку добавления» от диска в баре (owner 2026-09-08: на табе
  // гардероба диск «＋» добавляет вещь в шкаф вместо отдельной плавающей пилюли). Диск живёт
  // вне экрана и до `addRef` шторки не дотягивается, а параметр роута — штатный канал
  // react-navigation без нового стора. Монотонное число, чтобы повторный тап отличался.
  Wardrobe: { addSeq?: number } | undefined;
  Profile: undefined;
  // SWAP 2.0 (`08-wave1-spec.md` §6, `TabNavigator2`): Сегодня · Шкаф · [+ Вещь] · Стиль · Магазины.
  // Шкаф — тот же роут `Wardrobe`; «+» — кнопка-действие поверх слота `Add`.
  Today: undefined;
  Add: undefined;
  Style: undefined;
  // Волна 2: лента с опорой (13к) — из строки «не хватает» Шкафа, «Подобрать к ней», слота «Сегодня».
  // Волна 3: «В твоём направлении» — тап по строке на результате мудборда (`seq` — повторный вход).
  Shops:
    | {
        query?: ShopsQuery;
        similar?: ShopsSimilar;
        style?: { seq: number };
        /** «В духе знака» с карты знака: `name` — знак в родительном («Козерога»), `key` — для глифа. */
        sign?: { seq: number; name: string; key?: string };
      }
    | undefined;
};

/** Лента 13ж «‹ Похожие на это платье»: тот же атомик, признаки исходной вещи (`fixed`). */
export interface ShopsSimilar {
  productId: number;
  title: string;
  photo?: string;
  seq?: number;
}

/** Лента 13к «‹ Сумка к пальто»: опора — её вещь, группы — чего не хватает. `seq` отличает
 *  повторный вход с той же опорой. */
export interface ShopsQuery {
  anchorId: number;
  /** Группы выдачи (`GET /shop/feed?groups=`): «Сумка к пальто» — одна, «Низ и обувь» — две. */
  groups: string[];
  /** Шапка: «Сумка к пальто». */
  title: string;
  /** Строка на карточках: «К твоему пальто» · «её не хватало». */
  reasonTitle: string;
  reasonSub?: string;
  /** Миниатюра опоры в шапке. */
  anchorPhoto?: string;
  seq?: number;
  /** Откуда пришла выдача с опорой — метка ухода в магазин (5.1 п. 8): строка «не хватает» Шкафа
   *  или по умолчанию лента с опорой (`feed2_query`). */
  origin?: 'wardrobe_missing';
}

export type Onboarding2ParamList = {
  OnbDeck: undefined;
  // `retake` — «Переснять фото» с раскрытия (7г): новое фото рендерится завтра, примерки сейчас нет.
  OnbPhoto: { retake?: boolean } | undefined;
  // Без параметров — ждём примерку входа. `photoSkipped` — примерки нет (фото отложено или примерить
  // не из чего): те же мерки и день рождения, потом «Сегодня» (владелец 19.10: «Потом» пропускает шаг).
  OnbWait: { photoSkipped: boolean } | undefined;
  OnbReveal: undefined;
};
