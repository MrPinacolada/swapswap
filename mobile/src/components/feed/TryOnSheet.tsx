import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import * as ImagePicker from 'expo-image-picker';
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import {
  ActivityIndicator,
  AppState,
  Linking,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { favoriteProduct, getShopProduct, productOut } from '../../api/shop';
import { runProductTryOn, runTryOn } from '../../api/tryon';
import { reportAppMetricaEvent } from '../../lib/appMetrica';
import { tryOnPhotoPickedProps } from '../../lib/funnelEvents';
import { haptics } from '../../lib/haptics';
import {
  fetchBalances,
  fetchBillingConfig,
  nudgeBot,
  paymentsAvailable,
  startPurchase,
  type BillingConfig,
} from '../../lib/payments';
import { windowFit } from '../../lib/narrowLayout';
import { tryOnBlocksReload } from '../../lib/otaReload';
import { paywallSession, type PaywallTrigger } from '../../lib/paywallTelemetry';
import { assetToJpegFile } from '../../lib/pickItemPhotos';
import { adMarkLine, SHOP_COPY } from '../../lib/shopScreen';
import { track } from '../../lib/telemetry';
import { useCredits } from '../../store/credits';
import { useShop } from '../../store/shop';
import { holdReload } from '../../store/fullScreen';
import { PinchZoom } from '../ui/PinchZoom';
import { color, font, radius, space } from '../../theme';
import type { FeedItem } from '../../types/item';
import type { ShopProductCard } from '../../types/shop';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';
import { WaitingLine } from '../ui/WaitingLine';

export interface TryOnSheetHandle {
  open: (item: FeedItem) => void;
  /** Товар магазина из ленты Shop (05.10): та же шторка и тот же путь, что у вещи. */
  openProduct: (product: ShopProductCard) => void;
}

/** Что примеряем. Шторке от вещи и от товара нужно одно и то же: id для запроса, первое фото до
 * результата и ключ сессионного кэша. */
interface Subject {
  kind: 'item' | 'product';
  id: number;
  /** Ключ кэша и `recyclingKey`: id вещи и id товара живут в разных таблицах и могут совпасть. */
  key: string;
  photo: string | null;
  /** Название: у товара нужно плашке «ты ушла в магазин» (`store/shop.noteOut`). */
  title: string;
  /** Только у вещи: фото не студийное (`tryon_photo_ok === false`). */
  roughPhoto: boolean;
}

function itemSubject(item: FeedItem): Subject {
  return {
    kind: 'item',
    id: item.id,
    key: `item-${item.id}`,
    photo: item.photos[0] ?? null,
    title: item.title,
    roughPhoto: item.tryon_photo_ok === false,
  };
}

function productSubject(product: ShopProductCard): Subject {
  return {
    kind: 'product',
    id: product.id,
    key: `product-${product.id}`,
    photo: product.pictures[0] ?? null,
    title: product.title,
    roughPhoto: false,
  };
}

interface Props {
  /** §4.2 (ревью 2026-08-28): шторка закрывает карточку на ~30-60с платной примерки — dwell-часы
   * деки обязаны стоять, иначе dwell завышается КОРРЕЛИРОВАННО с tryon_available-вещами. */
  onVisibleChange?: (visible: boolean) => void;
  /** Человек ушёл в магазин кнопкой под результатом: товар при этом лёг в сохранённые, и
   * экрану, который держит своё сердце (экран товара), есть что поправить у себя. */
  onStoreOut?: (productId: number) => void;
}

type Stage = 'idle' | 'busy' | 'done';

// #1 (owner 2026-07-25): session-scoped last try-on per item — reopening the sheet on the SAME item
// restores the previous result instead of a blank idle. TTL bounds staleness (the presigned
// result_url stays valid within it); a full server-side persist is the follow-up (как у образов §4.1).
const LAST_TRYON_TTL_MS = 50 * 60 * 1000;

// Кадр результата — человек В ПОЛНЫЙ РОСТ (фигуры пресетов 677×1200 и рендеры fashn по ним);
// коробка героя в режиме результата держит эту пропорцию, а не 3/4 кадра вещи.
const RESULT_RATIO = 677 / 1200;
const lastTryOns = new Map<string, { resultUri: string; remaining: number | null; at: number }>();

/**
 * D-46: virtual try-on straight from a swipe card. NO consent step — try-on rides the entry
 * trans-border consent (owner override); a missing grant surfaces the backend's 403 as a toast,
 * not an inline consent sheet («не плодить запросы consent»). The body photo is picked, sent, and
 * deleted server-side after the single call. Presented over the deck; the deck never advances.
 */
export const TryOnSheet = forwardRef<TryOnSheetHandle, Props>(function TryOnSheet(
  { onVisibleChange, onStoreOut },
  ref,
) {
  const insets = useSafeAreaInsets();
  const sheet = useRef<BottomSheetModal>(null);
  const [subject, setSubject] = useState<Subject | null>(null);
  // Какой предмет открыт СЕЙЧАС: ответ про пометку рекламы приходит позже, и к тому времени
  // шторку могли открыть уже на другом товаре.
  const subjectKey = useRef<string | null>(null);
  // Товар: строка пометки рекламы под кнопкой «В магазин» (юрлицо и erid). В карточке ленты этих
  // полей нет, их отдаёт экран товара. null — ещё не приехала или не приедет: без пометки
  // кнопки нет вовсе, уход в магазин это реклама и без неё не показывается (legal 05.10).
  const [adLine, setAdLine] = useState<string | null>(null);
  const [outBusy, setOutBusy] = useState(false);
  const [stage, setStage] = useState<Stage>('idle');
  const [resultUri, setResultUri] = useState<string | null>(null);
  // Ссылка на результат уже есть, а пикселей ещё нет. Взводится ТОЛЬКО после свежего расчёта:
  // при восстановлении из кэша считать нечего, и держать там оверлей «Накладываем вещь…» значило
  // бы врать. Снимается по onLoad картинки.
  const [awaitingPaint, setAwaitingPaint] = useState(false);
  const [remaining, setRemaining] = useState<number | null>(null);
  // Bug #3: ошибка рендерится ИНЛАЙН в шторке — toast монтируется под BottomSheetModal
  // (portal host рисуется поверх) и был физически невидим: любая ошибка выглядела как
  // «молча грузит и показывает ту же фотку вещи».
  const [error, setError] = useState<string | null>(null);
  // D-55 PR-M1: zero-экран. 402 tryon_no_credits → на Android/direct показываем пакеты
  // (каталог с сервера, оплата во внешнем браузере ЮKassa); на iOS payments-модуль — стаб,
  // остаётся только честное «примерки закончились» (Apple 3.1.1).
  const [noCredits, setNoCredits] = useState(false);
  const [billing, setBilling] = useState<BillingConfig | null>(null);
  // D-160: касса глазами приложения (`client:paywall`) — одна сессия на открытие шторки.
  const [paywall] = useState(() => paywallSession('tryon'));
  const [pack, setPack] = useState<string | null>(null);
  const [buying, setBuying] = useState(false);
  // Открыта ли шторка ЛОГИЧЕСКИ. Нужен отдельно от present(): после возврата из внешней
  // активности (галерея, браузер с оплатой) модалка может схлопнуться, оставив на экране один
  // бэкдроп, — и отличить «схлопнулась сама» от «юзер закрыл» больше нечем.
  const openRef = useRef(false);
  // То же самое, но реактивно: занятость для автоприменения OTA считается при рендере (см. ниже),
  // а ref перерисовку не двигает. Держим оба, потому что `openRef` читается внутри асинхронных
  // обработчиков, где стейт был бы протухшим замыканием.
  const [open, setOpen] = useState(false);
  // Человек ушёл во ВНЕШНЮЮ активность прямо отсюда — галерея или браузер ЮKassa. Пока он не
  // вернулся и не закрыл шторку, приложение обязано считать это серединой пути, а не «отошёл»:
  // возврат из оплаты выглядит как обычное возвращение из фона, и перезагрузка на нём сломала бы
  // ровно тот путь, который чинили в июле (см. обработчик AppState ниже).
  const [externalPending, setExternalPending] = useState(false);
  // Баланс знаем заранее (стор грузится на входе в ленту) — поэтому шторка открывается сразу в
  // правильном состоянии, без прыжка. null = ещё ни разу не ответил сервер: показываем лоадер,
  // а не угадываем (owner 2026-07-30, «моргает стейт»).
  const credits = useCredits((s) => s.tryon);
  const refreshCredits = useCredits((s) => s.refresh);

  /** Баланс → что показывать. Ноль = сразу касса, ещё до выбора фото. */
  const applyBalance = useCallback(
    (balance: number, trigger: PaywallTrigger) => {
      setRemaining(balance);
      useCredits.getState().set('tryon', balance);
      if (balance > 0) return;
      setNoCredits(true);
      if (paymentsAvailable) {
        void fetchBillingConfig().then((cfg) => {
          setBilling(cfg);
          const packs = cfg?.products.filter((p) => p.wallet === 'tryon') ?? [];
          const preselect = packs[1] ?? packs[0];
          if (cfg?.enabled && preselect) setPack(preselect.key);
          paywall.shown(trigger, Boolean(cfg?.enabled && packs.length));
        });
      } else {
        void nudgeBot('tryon');
        paywall.shown(trigger, false);
      }
    },
    [paywall],
  );

  const present = useCallback(
    (next: Subject) => {
      track('client:tap', { target: 'tryon_open' }); // D-60: шит — не экран, screen_view не видит
      setSubject(next);
      subjectKey.current = next.key;
      setAdLine(null);
      setOutBusy(false);
      if (next.kind === 'product') {
        // Заранее, на открытии: к результату примерки (десятки секунд) строка уже на месте.
        getShopProduct(next.id)
          .then((detail) => {
            if (subjectKey.current === next.key) setAdLine(adMarkLine(detail));
          })
          .catch(() => undefined);
      }
      setError(null);
      setNoCredits(false);
      paywall.reset();
      // #1: повторное открытие на ТОЙ ЖЕ вещи возвращает прошлый результат (свежий кэш), иначе idle.
      const cached = lastTryOns.get(next.key);
      if (cached && Date.now() - cached.at < LAST_TRYON_TTL_MS) {
        setResultUri(cached.resultUri);
        setRemaining(cached.remaining);
        setStage('done');
      } else {
        setResultUri(null);
        setRemaining(null);
        setStage('idle');
      }
      openRef.current = true;
      setOpen(true);
      setExternalPending(false);
      onVisibleChange?.(true);
      sheet.current?.present();
      // Баланс спрашиваем СРАЗУ (owner 2026-07-30: «я всё ещё должен выбрать фото, загрузить,
      // подождать — и только потом узнать, что надо докупить»). Раньше приложение узнавало
      // остаток только из ответа на примерку, поэтому нулевой баланс всплывал уже ПОСЛЕ
      // выбора фото и загрузки. Один лёгкий запрос на открытие честнее минуты впустую.
      // Известное значение применяем синхронно, в том же кадре: моргать нечему.
      const known = useCredits.getState().tryon;
      if (known != null) applyBalance(known, 'open_zero');
      void refreshCredits(); // тихо освежаем на случай покупки с другого устройства
    },
    [applyBalance, refreshCredits, onVisibleChange, paywall],
  );

  useImperativeHandle(
    ref,
    () => ({
      open: (item) => present(itemSubject(item)),
      openProduct: (product) => present(productSubject(product)),
    }),
    [present],
  );

  // Возврат из ВНЕШНЕГО экрана — точка, где приложение обязано пересобрать состояние.
  // Два наблюдаемых бага (owner 2026-07-30, подтверждено логами прода): (1) после галереи
  // шторка исчезала, оставляя бэкдроп, а запрос жил своей жизнью 27с; (2) после оплаты в
  // браузере купленная примерка не появлялась до перезапуска — WebSocket на время фона
  // отваливался, и событие billing:credited терялось безвозвратно (переслать его некому).
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next !== 'active' || !openRef.current) return;
      sheet.current?.present(); // idempotent: если шторка на месте — ничего не делает
      if (noCredits) {
        void fetchBalances().then((b) => {
          if (b && b.balance > 0) {
            setNoCredits(false);
            setError(null);
            setRemaining(b.balance);
          }
        });
      }
    });
    return () => sub.remove();
  }, [noCredits]);

  /**
   * Занятость для автоприменения OTA (`lib/otaReload.ts` → `store/fullScreen.ts`). Самый дорогой
   * из всех блокирующих случаев: результат примерки не сохраняется на бэке, он живёт в модульной
   * переменной `lastTryOns` и умрёт вместе с рантаймом. За него платят баллами или деньгами через
   * ЮKassa — то есть перезагрузка здесь означает «заплатил и не увидел ничего», причём без
   * ошибки на экране.
   *
   * Критерий вынесен чистой функцией и заперт тестами: стадий у шторки пять, и «свободна» она
   * ровно в одной.
   */
  const blocksReload = tryOnBlocksReload({
    open,
    stage,
    hasResult: resultUri != null,
    noCredits,
    buying,
    awaitingExternalReturn: externalPending,
  });
  useEffect(() => (blocksReload ? holdReload('tryon') : undefined), [blocksReload]);

  const renderBackdrop = useCallback(
    (props: BottomSheetBackdropProps) => (
      <BottomSheetBackdrop {...props} appearsOnIndex={0} disappearsOnIndex={-1} pressBehavior="close" />
    ),
    [],
  );

  const runWithPhoto = useCallback(async () => {
    if (subject == null) return;
    setExternalPending(true); // галерея — чужая активность, возвращение из неё не «человек отошёл»
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
    setExternalPending(false);
    // Галерея — отдельная активность; на возврате модалка схлопывалась и юзер 27 секунд
    // смотрел на голый бэкдроп, пока примерка считалась на сервере.
    sheet.current?.present();
    if (res.canceled || !res.assets[0]) {
      setStage(resultUri ? 'done' : 'idle');
      return;
    }
    // Аналитика v2, волна 2: ступень «выбрала фото» воронки примерки (§5). Фото здесь только из
    // галереи; вещь Даром и товар Shop различает `subject`.
    track('client:tryon_photo_picked', tryOnPhotoPickedProps('gallery', subject.kind));
    setStage('busy');
    setError(null);
    try {
      // iOS-галерея отдаёт HEIC — бэк принимает только JPEG/PNG; пере-кодируем перед отправкой.
      const body = await assetToJpegFile(res.assets[0]);
      const out =
        subject.kind === 'product'
          ? await runProductTryOn(subject.id, body)
          : await runTryOn(subject.id, body);
      track('client:tryon_viewed'); // D-60: результат реально показан юзеру (сервер знает вызов)
      // Порядок важен: взводим ДО setResultUri, иначе между сменой ссылки и ререндером
      // проскакивает кадр с фото вещи под уже снятым оверлеем.
      setAwaitingPaint(true);
      setResultUri(out.result_url);
      setRemaining(out.remaining_today);
      setStage('done');
      // Последняя примерка потрачена → показываем, где взять ещё, ПРЯМО СЕЙЧАС, под результатом.
      // Раньше человек узнавал об этом только на следующей попытке: сначала выбирал фото, ждал,
      // и лишь потом получал 402 (owner 2026-07-30). Бот на iOS будится в тот же момент — до
      // стены, а не у стены.
      if (out.remaining_today <= 0) applyBalance(out.remaining_today, 'after_last');
      // #1: запоминаем на сессию — повторное открытие шторки на этой вещи вернёт результат.
      lastTryOns.set(subject.key, {
        resultUri: out.result_url,
        remaining: out.remaining_today,
        at: Date.now(),
      });
    } catch (e) {
      setAwaitingPaint(false); // ошибка → пикселей не будет, оверлей снимаем
      // D-55: пустой баланс — не ошибка, а zero-состояние с кассой (где она разрешена).
      if (e instanceof ApiClientError && e.code === 'tryon_no_credits') {
        setNoCredits(true);
        // iOS: кассы в приложении нет, поэтому единственный способ дать человеку выход —
        // сообщение ВНЕ приложения. Экран о боте по-прежнему молчит (Apple 3.1.1(a)).
        if (!paymentsAvailable) {
          void nudgeBot('tryon');
          paywall.shown('api_402', false);
        }
        if (paymentsAvailable) {
          void fetchBillingConfig().then((cfg) => {
            setBilling(cfg);
            const packs = cfg?.products.filter((p) => p.wallet === 'tryon') ?? [];
            const preselect = packs[1] ?? packs[0];
            if (cfg?.enabled && preselect) setPack(preselect.key);
            paywall.shown('api_402', Boolean(cfg?.enabled && packs.length));
          });
        }
        setStage(resultUri ? 'done' : 'idle');
        return;
      }
      // 403 trans_border_consent_required / 429 tryon_quota_exceeded → friendly backend copy.
      setError(
        e instanceof ApiClientError && e.message
          ? e.message
          : 'Не получилось примерить. Попробуй ещё раз.',
      );
      setStage(resultUri ? 'done' : 'idle');
    }
  }, [subject, resultUri, applyBalance, paywall]);

  /**
   * «В магазин» под результатом примерки товара (T-tryon-shop-1): тот же уход, что с экрана
   * товара. Ссылка с subid открывается во внешнем браузере, товар ложится в сохранённые, лента
   * получает запись для плашки возвращения. Шторка остаётся открытой: с сайта человек вернётся
   * к своему результату.
   */
  const goOut = useCallback(() => {
    if (subject == null || subject.kind !== 'product' || outBusy) return;
    const { id, title, photo } = subject;
    setOutBusy(true);
    setError(null);
    haptics.commit();
    // `tryon` — метка «ушла кнопкой под результатом примерки» в событии ухода.
    productOut(id, null, 'tryon')
      .then(({ url }) => {
        // Security 21.09 (M-2): ссылка из фида магазина; в системный браузер только http(s).
        if (!/^https?:\/\//i.test(url)) throw new Error('bad_scheme');
        return Linking.openURL(url);
      })
      .then(() => {
        reportAppMetricaEvent('shop_out'); // D-165: та же продуктовая конверсия, что с экрана товара
        favoriteProduct(id)
          .then((count) => useShop.getState().dispatchUnseen({ type: 'server', count }))
          .catch(() => undefined);
        useShop.getState().noteOut({ id, title, photo });
        onStoreOut?.(id);
      })
      .catch(() => setError(SHOP_COPY.openFailed))
      .finally(() => setOutBusy(false));
  }, [subject, outBusy, onStoreOut]);

  const buy = useCallback(async () => {
    if (!pack) return;
    paywall.payTapped(); // «Оплатить» пишет сервер; здесь — только чтобы закрытие не считалось уходом
    setBuying(true);
    // Отметка снимается ТОЛЬКО закрытием шторки, а не возвращением из фона. Снять её в
    // AppState-обработчике не выйдет: решение об автоперезагрузке принимается на том же событии,
    // и порядок двух слушателей ничем не гарантирован — выиграл бы тот, кто раньше подписался.
    setExternalPending(true);
    try {
      await startPurchase(pack); // внешний браузер ЮKassa; зачисление придёт по WS/боту
      setNoCredits(false);
    } catch (e) {
      setExternalPending(false); // браузер так и не открылся — ждать оттуда некого
      setError(
        e instanceof ApiClientError && e.message ? e.message : 'Не получилось открыть оплату.',
      );
    } finally {
      setBuying(false);
    }
  }, [pack, paywall]);

  // Страховка от вечного оверлея: onLoad может не прийти совсем — presigned-ссылка протухла,
  // сеть оборвалась, картинка битая. Тогда через 12с показываем что есть, а не крутим спиннер
  // поверх результата, который уже не появится.
  useEffect(() => {
    if (!awaitingPaint) return;
    const t = setTimeout(() => setAwaitingPaint(false), 12_000);
    return () => clearTimeout(t);
  }, [awaitingPaint]);

  const hero = resultUri ?? subject?.photo ?? null;
  // Пока результат НЕ отрисован, экран обязан вести себя как «ещё считаем». Ссылка приходит
  // раньше пикселей: между `setResultUri` и первым кадром на месте героя лежит фото ВЕЩИ, и
  // expo-image кросс-фейдит с него на результат — человек видит чужую картинку, потом моргание
  // (owner 2026-08-01). Поэтому ждём onLoad, а не приход URL.
  const showingResult = resultUri != null && !awaitingPaint;
  // Кнопка ухода есть только у результата товара и только вместе со своей пометкой рекламы.
  const storeCta = subject?.kind === 'product' && showingResult && adLine != null;
  const { height: winH, width: winW } = useWindowDimensions();
  // M-04: касса внутри шторки — ряд из 3–4 пакетов с `flex: 1`. В узком окне на пакет
  // приходилось ~38 dp, и «249 ₽» переносился по знакам. Ниже порога ряд становится колонкой.
  const fit = windowFit(winW);

  return (
    <BottomSheetModal
      ref={sheet}
      // Высота ИДЁТ ПО КОНТЕНТУ, с потолком в 86% экрана. Раньше здесь стоял фиксированный
      // snapPoints={['86%']} — и после того, как фото получило потолок высоты, под коротким
      // состоянием (ошибка / первый вход) оставалась пустая простыня в треть экрана.
      // Прежний запрет на dynamic sizing («gorhom v5 добавляет второй snap по контенту, баг
      // в потолок») относился к случаю, когда динамика соседствует с snapPoints. Без snapPoints
      // конфликта нет — так же сделан AppDialog.
      enableDynamicSizing
      maxDynamicContentSize={Math.round(winH * 0.86)}
      enablePanDownToClose
      onDismiss={() => {
        if (noCredits) paywall.closed(); // D-160: ушла со стены, не нажав «Оплатить»
        openRef.current = false;
        setOpen(false);
        setExternalPending(false);
        onVisibleChange?.(false);
      }}
      backdropComponent={renderBackdrop}
      handleIndicatorStyle={styles.indicator}
      backgroundStyle={styles.bg}
    >
      <BottomSheetScrollView
        style={styles.scroll}
        contentContainerStyle={[
          styles.content,
          { paddingBottom: insets.bottom + space.lg, paddingHorizontal: fit.gutter },
        ]}
      >
        {subject == null ? null : (
          <>
            <Text
            style={[styles.title, fit.narrow && { fontSize: fit.sheetTitleFontSize }]}
            numberOfLines={1}
          >
              {showingResult ? 'Вот как это на тебе' : 'Примерить эту вещь'}
            </Text>
            {/* Потолок высоты фото — РАЗНЫЙ по режимам. Без потолка герой съедал почти всю
                шторку в 86%, и на пути с ошибкой всё полезное — текст отказа, подсказка,
                «Примерить на себе» и остаток примерок — выдавливалось к самой кромке экрана
                (поймано на симуляторе 2026-08-21) — поэтому у ИСХОДНИКА (фото вещи) потолок
                прежний, 42%. А результат — человек в полный рост (owner 2026-08-27): под 42%
                фигура резалась кавером по голове и ступням, разглядывать посадку было не на
                чем. Ему — 58%, остальное дотягивается скроллом шторки. */}
            <View
              style={[
                styles.heroWrap,
                { maxHeight: Math.round(winH * (resultUri ? 0.58 : 0.42)) },
              ]}
            >
              {hero ? (
                // Пинч-зум результата примерки (owner): разглядеть посадку двумя пальцами.
                <PinchZoom style={resultUri ? styles.heroTall : styles.hero}>
                  {resultUri ? (
                    // Полный рост целиком: contain у переднего слоя показывает кадр без обрезки,
                    // а подложка fill из ТОГО ЖЕ кадра закрашивает боковые поля — приём
                    // TodayStrip (B-обёртка фона), никаких белых рамок и серых полос.
                    <Img
                      uri={resultUri}
                      style={StyleSheet.absoluteFill}
                      contentFit="fill"
                      recyclingKey={`tryon-${subject.key}-result-back`}
                    />
                  ) : null}
                  {/* recyclingKey меняется вместе с ИСТОЧНИКОМ. При неизменном ключе expo-image
                      переиспользует вьюху и кросс-фейдит (transition=180) с фото вещи прямо на
                      результат — то самое моргание. Разные ключи = разные вьюхи, перехода между
                      чужими кадрами нет. */}
                  <Img
                    uri={hero}
                    style={StyleSheet.absoluteFill}
                    contentFit={resultUri ? 'contain' : 'cover'}
                    recyclingKey={`tryon-${subject.key}-${resultUri ? 'result' : 'source'}`}
                    onLoad={awaitingPaint ? () => setAwaitingPaint(false) : undefined}
                  />
                </PinchZoom>
              ) : (
                <View style={[styles.hero, styles.heroEmpty]} />
              )}
              {showingResult ? (
                <View style={styles.chip} pointerEvents="none">
                  <Ionicons name="body-outline" size={13} color={color.onAccent} />
                  <Text style={styles.chipText}>Примерка</Text>
                </View>
              ) : null}
              {stage === 'busy' || awaitingPaint ? (
                <View style={styles.busy} pointerEvents="none">
                  <ActivityIndicator color={color.white} />
                  {/* Верхняя строка стабильна: она говорит, ЧТО происходит, и подменять её
                      приятностями нельзя. Крутится только нижняя. */}
                  <Text style={styles.busyText}>Накладываем вещь…</Text>
                  <WaitingLine style={styles.busySub} />
                </View>
              ) : null}
            </View>

            {error ? <Text style={styles.error}>{error}</Text> : null}
            {/* Owner 2026-07-30: на экране покупки — только цены и кнопка. Советы «как фоткаться»
                и оговорка про качество фото вещи сейчас не к месту: человек решает, платить ли,
                а не как снимать. Возвращаются, как только баланс появится. */}
            {stage === 'idle' && !noCredits ? (
              <Text style={styles.hint}>
                Чтобы вещь села точно: фото в полный рост, анфас, при хорошем свете.
              </Text>
            ) : null}
            {/* Товар магазина (legal 05.10): по результату человек решает о покупке, поэтому
                прямо говорим, что это не фото. У вещи Даром такой строки нет и не было. */}
            {subject.kind === 'product' && showingResult ? (
              <Text style={styles.note}>
                Изображение создано автоматически. Посадка и цвет могут отличаться.
              </Text>
            ) : null}
            {storeCta ? (
              // Стоит выше кассы и «Другого фото»: результат уже есть, и следующее действие по
              // нему одно. Остаётся на месте и когда примерки кончились: уход в магазин бесплатный.
              <View>
                <Button
                  label={SHOP_COPY.toStore}
                  onPress={goOut}
                  loading={outBusy}
                  disabled={outBusy}
                  accessibilityRole="link"
                />
                <Text style={styles.ad} numberOfLines={1} accessibilityLabel={adLine ?? undefined}>
                  {adLine}
                </Text>
              </View>
            ) : null}
            {subject.roughPhoto && !noCredits ? (
              // PM-gate: винит ФОТО, не владельца; false-only (легаси-null молчит), кнопку не блокирует.
              <Text style={styles.note}>Фото вещи не студийное — примерка может быть неточной.</Text>
            ) : null}
            {credits == null && !resultUri ? (
              // Первый запуск: сервер ещё не ответил. Показать кнопку и тут же спрятать её —
              // то самое моргание; показать кассу — соврать. Ждём.
              <View style={styles.pending}>
                <ActivityIndicator color={color.muted} />
              </View>
            ) : noCredits ? (
              // D-55: zero-состояние. Android/direct — пакеты + оплата (внешний браузер ЮKassa);
              // iOS — payments-модуль стаб (paymentsAvailable=false) → только честный текст.
              <View style={styles.zero}>
                <Text style={styles.zeroTitle}>Примерки закончились</Text>
                {paymentsAvailable && billing?.enabled ? (
                  <>
                    <View style={[styles.packs, fit.narrow && styles.packsColumn]}>
                      {billing.products.filter((p) => p.wallet === 'tryon').map((p) => (
                        <Pressable
                          key={p.key}
                          onPress={() => {
                            setPack(p.key);
                            paywall.packSelected(p.key);
                          }}
                          accessibilityRole="radio"
                          accessibilityState={{ selected: pack === p.key }}
                          style={[styles.pack, pack === p.key && styles.packOn]}
                        >
                          <Text style={styles.packCount}>{p.credits} шт</Text>
                          <Text style={styles.packPrice}>{p.price_rub} ₽</Text>
                        </Pressable>
                      ))}
                    </View>
                    <Button
                      label={
                        pack
                          ? `Оплатить ${billing.products.find((p) => p.key === pack)?.price_rub ?? ''} ₽`
                          : 'Выбери пакет'
                      }
                      onPress={() => void buy()}
                      loading={buying}
                      disabled={buying || !pack}
                    />
                  </>
                ) : (
                  <Text style={styles.note}>Новые примерки появятся позже.</Text>
                )}
              </View>
            ) : (
              <>
                <Button
                  label={stage === 'done' ? 'Другое фото' : 'Примерить на себе'}
                  // Залитая кнопка на экране одна: рядом с «В магазин» повтор примерки уходит в контур.
                  variant={storeCta ? 'ghost' : 'primary'}
                  onPress={() => void runWithPhoto()}
                  loading={stage === 'busy'}
                  disabled={stage === 'busy'}
                />
                {/* Owner 2026-07-30: строку про обработку фото из-под кнопки убрали — она
                    дублирует Политику и утяжеляла главное действие. Остаток примерок остался:
                    это состояние, которое человеку нужно видеть здесь и сейчас. */}
                {remaining != null ? (
                  <Text style={styles.note}>Осталось примерок: {remaining}</Text>
                ) : null}
              </>
            )}
          </>
        )}
      </BottomSheetScrollView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  // Шторка фиксированной высоты 86%: при длинном контенте (подсказка про фото + блок
  // пакетов + кнопка оплаты) низ уезжал за край и был физически недостижим — owner прислал
  // скриншоты, где обрезаны и текст про обработку фото, и кнопка «Оплатить».
  scroll: { flex: 1 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 14 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  heroWrap: { borderRadius: radius.lg, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  hero: { width: '100%', aspectRatio: 3 / 4 },
  // Режим результата: пропорция полного роста. Потолок высоты всё равно режет коробку на
  // невысоких экранах — там кадр целиком держит contain, а не пропорция коробки.
  heroTall: { width: '100%', aspectRatio: RESULT_RATIO },
  hint: { fontFamily: font.medium, fontSize: 13, lineHeight: 19, color: color.ink },
  // Пометка рекламы под «В магазин»: те же метрики, что у строки в доке экрана товара (D-0.31).
  ad: {
    marginTop: 8,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 8.5,
    lineHeight: 12,
    color: color.muted,
    opacity: 0.55,
  },
  heroEmpty: { backgroundColor: color.surfaceSunk },
  chip: {
    position: 'absolute',
    top: 12,
    left: 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: color.accentDeep,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 11,
  },
  chipText: { color: color.onAccent, fontFamily: font.semibold, fontSize: 12 },
  busy: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    backgroundColor: 'rgba(31,25,30,0.55)',
  },
  busyText: { color: color.white, fontFamily: font.semibold, fontSize: 15 },
  busySub: {
    color: 'rgba(255,255,255,0.82)',
    fontFamily: font.regular,
    fontSize: 13,
    textAlign: 'center',
    paddingHorizontal: 28,
  },
  error: { fontFamily: font.medium, fontSize: 14, lineHeight: 20, color: color.accentDeep },
  note: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
  pending: { paddingVertical: 22, alignItems: 'center' },
  // D-55 zero-состояние: компактная касса внутри шторки.
  zero: { gap: 10 },
  zeroTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  packs: { flexDirection: 'row', gap: 8 },
  // M-04: в колонку — цена и количество остаются целыми словами, а не переносятся по знакам.
  packsColumn: { flexDirection: 'column' },
  pack: {
    flex: 1,
    alignItems: 'center',
    gap: 2,
    paddingVertical: 10,
    borderRadius: radius.md,
    borderWidth: 1.5,
    borderColor: color.line,
  },
  packOn: { borderColor: color.accentDeep, backgroundColor: color.accentTint },
  packCount: { fontFamily: font.semibold, fontSize: 14, color: color.ink },
  packPrice: { fontFamily: font.medium, fontSize: 13, color: color.accentDeep },
});
