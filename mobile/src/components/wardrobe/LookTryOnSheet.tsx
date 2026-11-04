import { Ionicons } from '@expo/vector-icons';
import {
  BottomSheetBackdrop,
  BottomSheetModal,
  BottomSheetScrollView,
} from '@gorhom/bottom-sheet';
import type { BottomSheetBackdropProps } from '@gorhom/bottom-sheet';
import * as ImagePicker from 'expo-image-picker';
import {
  Fragment,
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from 'react';
import { ActivityIndicator, AppState, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import type { PhotoFile } from '../../types/photo';
import { tryOnLook } from '../../api/wardrobe';
import { lookTryOnResultProps, tryOnPhotoPickedProps } from '../../lib/funnelEvents';
import { haptics } from '../../lib/haptics';
import {
  fetchBalances,
  fetchBillingConfig,
  nudgeBot,
  paymentsAvailable,
  startPurchase,
  type BillingConfig,
} from '../../lib/payments';
import { paywallSession } from '../../lib/paywallTelemetry';
import { assetToJpegFile } from '../../lib/pickItemPhotos';
import { track } from '../../lib/telemetry';
import { tryonSlotLabel } from '../../lib/wardrobe';
import { holdReload } from '../../store/fullScreen';
import { color, font, radius, space } from '../../theme';
import type { LookSlot, LookTryOnAccepted } from '../../types/wardrobe';
import { onWsMessage } from '../../ws/socket';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';
import { PinchZoom } from '../ui/PinchZoom';

export interface LookTryOnHandle {
  /** `serverResult` — персистентный результат из LookRead (переживает рестарт приложения):
   * используется, когда сессионный кэш пуст/протух. URL пресайнится на чтении лука. */
  open: (
    lookId: number,
    previewSlots: LookSlot[],
    serverResult?: { url: string; failedSlot: LookSlot | null } | null,
  ) => void;
  /** Цепочка в полёте (202 принят, финальный WS-ивент ещё не пришёл). Композер спрашивает это в
   * beforeRemove: уход с экрана размонтирует шторку, и результат пропадёт. */
  isBusy: () => boolean;
}

type Stage = 'idle' | 'busy' | 'done' | 'failed';

/** Финальный WS-ивент обязан прийти сильно раньше: цепочка из 2 вещей — это ~1-3 минуты fashn.
 * Таймаут ловит потерянный при реконнекте сокета ивент, чтобы шторка не крутилась вечно. */
const RESULT_TIMEOUT_MS = 5 * 60 * 1000;

interface LastRun {
  resultUri: string;
  failedSlot: string | null;
  remaining: number | null;
  promo: boolean;
  steps: LookSlot[];
  at: number;
}

/** Последний результат примерки per look — МОДУЛЬНЫЙ кэш, а не стейт шторки: шторка живёт внутри
 * экрана композера и умирает при уходе с него, а owner ждёт прошлую удачную примерку при повторном
 * открытии (баг 2026-07-24). TTL ~50 мин — presigned-URL результата истекает через час, дольше
 * держать нечего. Настоящая персистентность (GET-статус/результат с бэка) — в бэклоге §4.1. */
const lastRuns = new Map<number, LastRun>();
const LAST_RUN_TTL_MS = 50 * 60 * 1000;

/**
 * §4.1: примерка ОБРАЗА цепочкой fashn-вызовов. Шторка сама себе cost-confirm: шаги цепочки +
 * «потратится 1 бесплатная примерка — если образ соберётся целиком» видны ДО выбора фото.
 * POST отвечает 202, прогресс и результат едут по WS (`look:tryon_step` → `done`/`partial`/
 * `failed`); списание — только за полный успех, поэтому partial/failed честно говорят «попытка
 * не потратилась». Шторку можно закрыть — на финальном ивенте она откроется сама (present()).
 * Consent-паттерн как в одиночном TryOnSheet: 403/429 бэка показываем инлайном, не своим флоу.
 */
export const LookTryOnSheet = forwardRef<LookTryOnHandle, { onNoCredits?: () => Promise<boolean> }>(
  function LookTryOnSheet({ onNoCredits }, ref) {
    const insets = useSafeAreaInsets();
    const sheet = useRef<BottomSheetModal>(null);
    const [lookId, setLookId] = useState<number | null>(null);
    const [previewSlots, setPreviewSlots] = useState<LookSlot[]>([]);
    const [stage, setStage] = useState<Stage>('idle');
    const [error, setError] = useState<string | null>(null);
    const [body, setBody] = useState<PhotoFile | null>(null); // локальная копия — для ретрая
    const [accepted, setAccepted] = useState<LookTryOnAccepted | null>(null);
    const [progress, setProgress] = useState<{ step: number; total: number; slot: string } | null>(
      null,
    );
    const [resultUri, setResultUri] = useState<string | null>(null);
    const [failedSlot, setFailedSlot] = useState<string | null>(null);
    // D-55: zero-состояние кошелька LOOK (бесплатный лук истрачен, баланс образов пуст).
    // Android — пакеты ОБРАЗОВ + оплата (внешний браузер ЮKassa); iOS — payments-стаб → текст.
    const [noCredits, setNoCredits] = useState(false);
    const [billing, setBilling] = useState<BillingConfig | null>(null);
    const lookPacks = billing?.products.filter((p) => p.wallet === 'look') ?? [];
    const [pack, setPack] = useState<string | null>(null);
    const [buying, setBuying] = useState(false);
    // Человек ушёл отсюда в браузер ЮKassa. Возврат из оплаты выглядит как обычное возвращение
    // из фона, и жёсткое OTA (`lib/otaReload.ts`) перезапустило бы приложение ровно на нём: шторка
    // с кассой пропала бы, а досинхрон баланса ниже не случился бы (tester №6, 12.10). Снимается
    // только закрытием шторки — как в `TryOnSheet`, по той же причине (см. `buy`).
    const [externalPending, setExternalPending] = useState(false);
    useEffect(() => (externalPending ? holdReload('tryon') : undefined), [externalPending]);
    // D-160: касса глазами приложения (`client:paywall`) — одна сессия на открытие шторки.
    const [paywall] = useState(() => paywallSession('look'));

    // Зеркала для imperative-open и WS-listener'а (их замыкания создаются один раз — state там
    // протухший). Мутации — строго до useImperativeHandle (react-hooks/immutability).
    const busyRef = useRef(false);
    useEffect(() => {
      busyRef.current = stage === 'busy';
    }, [stage]);
    const acceptedRef = useRef<LookTryOnAccepted | null>(null);
    useEffect(() => {
      acceptedRef.current = accepted;
    }, [accepted]);
    // `client:look_tryon_result_viewed` — один раз на результат: номер запуска цепочки и номер
    // запуска, чей результат уже отмечен. Повторный финальный ивент того же запуска (реконнект
    // сокета) второго события не даёт; прошлый результат, показанный на повторном открытии
    // шторки, — не новый и не отмечается вовсе.
    const runSeq = useRef(0);
    const viewedRun = useRef(0);

    useImperativeHandle(
      ref,
      () => ({
        open: (id, slots, serverResult) => {
          if (busyRef.current) {
            // Повторный «Примерить» при живой цепочке — не сбрасываем прогресс, просто показываем.
            sheet.current?.present();
            return;
          }
          // Прошлый результат этого лука (owner): свежий сессионный кэш (несёт remaining/promo)
          // выигрывает; иначе — персистентный результат с бэка (переживает рестарт приложения).
          const cached = lastRuns.get(id);
          const fresh = cached != null && Date.now() - cached.at < LAST_RUN_TTL_MS ? cached : null;
          const restore =
            fresh ??
            (serverResult != null
              ? { resultUri: serverResult.url, failedSlot: serverResult.failedSlot }
              : null);
          setLookId(id);
          setPreviewSlots(slots);
          setError(null);
          setBody(null);
          setProgress(null);
          setNoCredits(false);
          setExternalPending(false);
          paywall.reset();
          if (restore != null) {
            setStage('done');
            setAccepted(
              fresh != null
                ? {
                    steps: fresh.steps,
                    total: fresh.steps.length,
                    promo: fresh.promo,
                    free_looks_left: 0, // в done-стейте не используется
                  }
                : null, // серверный рестор: промо/остаток неизвестны — ноты просто нет
            );
            setResultUri(restore.resultUri);
            setFailedSlot(restore.failedSlot);
          } else {
            setStage('idle');
            setAccepted(null);
            setResultUri(null);
            setFailedSlot(null);
          }
          sheet.current?.present();
        },
        isBusy: () => busyRef.current,
      }),
      [paywall],
    );

    const renderBackdrop = useCallback(
      (props: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop
          {...props}
          appearsOnIndex={0}
          disappearsOnIndex={-1}
          pressBehavior="close"
        />
      ),
      [],
    );

    // Живая подписка на WS только пока цепочка в полёте. setState — внутри колбэков listener'а /
    // таймера, не в теле эффекта (react-hooks/set-state-in-effect).
    useEffect(() => {
      if (stage !== 'busy' || lookId == null) return;
      const timer = setTimeout(() => {
        setError('Результат не дошёл — возможно, пропала связь. Попробуй ещё раз.');
        setStage('failed');
      }, RESULT_TIMEOUT_MS);
      const off = onWsMessage((msg) => {
        if (msg.look_id !== lookId) return;
        if (msg.type === 'look:tryon_step') {
          setProgress({
            step: Number(msg.step),
            total: Number(msg.total),
            slot: String(msg.slot),
          });
        } else if (msg.type === 'look:tryon_done' || msg.type === 'look:tryon_partial') {
          const resultUrl = String(msg.result_url);
          const failed = msg.failed_slot == null ? null : String(msg.failed_slot);
          const left = typeof msg.remaining === 'number' ? msg.remaining : null;
          lastRuns.set(lookId, {
            resultUri: resultUrl,
            failedSlot: failed,
            remaining: left,
            promo: acceptedRef.current?.promo ?? false,
            steps: acceptedRef.current?.steps ?? [],
            at: Date.now(),
          });
          setResultUri(resultUrl);
          setFailedSlot(failed);
          setError(null);
          setStage('done');
          haptics.arrive();
          sheet.current?.present(); // шторку закрыли — результат сам её откроет
          // Аналитика v2, волна 2: ступень «увидела результат» воронки примерки (§5). Шторка
          // открывается результатом сама, поэтому показ — здесь, а не на тапе.
          if (viewedRun.current !== runSeq.current) {
            viewedRun.current = runSeq.current;
            track(
              'client:look_tryon_result_viewed',
              lookTryOnResultProps({ type: String(msg.type), failedSlot: failed }),
            );
          }
        } else if (msg.type === 'look:tryon_failed') {
          setError('Не получилось примерить образ. Попытка не потратилась.');
          setStage('failed');
          haptics.oops();
          sheet.current?.present();
        }
      });
      return () => {
        clearTimeout(timer);
        off();
      };
    }, [stage, lookId]);

    const startRun = useCallback(
      async (file: PhotoFile) => {
        if (lookId == null) return;
        runSeq.current += 1; // новый запуск — его результат ещё не отмечен
        setStage('busy');
        setError(null);
        setProgress(null);
        // failedSlot НЕ сбрасываем: при фейле POST откатываемся в done со старым кадром — его
        // partial-нота должна пережить неудавшийся перезапуск (tester LOW-5). Терминальный
        // WS-ивент новой цепочки перезапишет его сам.
        try {
          const acc = await tryOnLook(lookId, file);
          setAccepted(acc);
        } catch (e) {
          // D-189: примерка образа в подписке. Нечем платить — сразу экран доступа. Шторку закрываем:
          // она рисуется поверх всех экранов и накрыла бы его.
          if (
            e instanceof ApiClientError &&
            (e.code === 'tryon_no_credits' || e.code === 'look_no_credits') &&
            onNoCredits &&
            (await onNoCredits())
          ) {
            sheet.current?.dismiss();
            setStage(resultUri ? 'done' : 'idle');
            return;
          }
          // D-55: пустой кошелёк ОБРАЗОВ — не ошибка, а zero-состояние с кассой луков.
          if (e instanceof ApiClientError && (e.code === 'look_no_credits' || e.code === 'tryon_no_credits')) {
            setNoCredits(true);
            if (!paymentsAvailable) {
              void nudgeBot('look');
              paywall.shown('api_402', false);
            }
            if (paymentsAvailable) {
              void fetchBillingConfig().then((cfg) => {
                setBilling(cfg);
                const packs = cfg?.products.filter((p) => p.wallet === 'look') ?? [];
                const preselect = packs[1] ?? packs[0];
                if (cfg?.enabled && preselect) setPack(preselect.key);
                paywall.shown('api_402', Boolean(cfg?.enabled && packs.length));
              });
            }
            setStage(resultUri ? 'done' : 'idle');
            return;
          }
          // 403 consent / 422 план — дружелюбная копия бэка инлайном.
          setError(
            e instanceof ApiClientError && e.message
              ? e.message
              : 'Не получилось запустить примерку. Попробуй ещё раз.',
          );
          setStage(resultUri ? 'done' : 'idle');
        }
      },
      [lookId, resultUri, paywall, onNoCredits],
    );

    const buy = useCallback(async () => {
      if (!pack) return;
      paywall.payTapped(); // «Оплатить» пишет сервер; здесь — чтобы закрытие не считалось уходом
      setBuying(true);
      // ДО ухода в браузер, и снимается НЕ на возвращении из фона: решение о перезапуске
      // принимается на том же событии AppState, и порядок двух слушателей ничем не гарантирован.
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

    // Вернулись в приложение из браузера с оплатой: пока платили, приложение было в фоне,
    // WebSocket отвалился и событие billing:credited потерялось — пересинхронизируем баланс
    // сами, иначе купленный лук не появится до перезапуска (owner 2026-07-30).
    useEffect(() => {
      const sub = AppState.addEventListener('change', (next) => {
        if (next !== 'active' || !noCredits) return;
        void fetchBalances().then((b) => {
          if (b && b.look_balance > 0) setNoCredits(false);
        });
      });
      return () => sub.remove();
    }, [noCredits]);

    const pickAndRun = useCallback(async () => {
      const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 });
      // Галерея — отдельная активность; на возврате модалка схлопывалась, оставляя бэкдроп
      // (owner 2026-07-30, тот же баг что в одиночной примерке). present() идемпотентен.
      sheet.current?.present();
      if (res.canceled || !res.assets[0]) return;
      // Аналитика v2, волна 2: «выбрала фото» воронки примерки образа (§5).
      track('client:tryon_photo_picked', tryOnPhotoPickedProps('gallery', 'look'));
      try {
        // iOS-галерея отдаёт HEIC — бэк принимает только JPEG/PNG; пере-кодируем перед отправкой.
        const file = await assetToJpegFile(res.assets[0]);
        setBody(file);
        await startRun(file);
      } catch {
        setError('Не получилось прочитать фото. Выбери другое.');
      }
    }, [startRun]);

    const retry = useCallback(async () => {
      if (body != null) {
        // Повтор с уже выбранным кадром: ступень «выбрала фото» у этого запуска тоже есть, но
        // фото не новое — `saved`, чтобы отчёт не путал повторы с новыми выборами.
        track('client:tryon_photo_picked', tryOnPhotoPickedProps('saved', 'look'));
        await startRun(body);
      } else await pickAndRun();
    }, [body, startRun, pickAndRun]);

    const steps: string[] = accepted?.steps ?? previewSlots;
    const doneStep = progress?.step ?? 0; // чип i «надет», когда цепочка ушла дальше него

    const stepText =
      progress != null
        ? `Надеваем ${tryonSlotLabel(progress.slot).toLocaleLowerCase('ru-RU')}…`
        : 'Готовим фото…';

    return (
      <BottomSheetModal
        ref={sheet}
        snapPoints={['86%']}
        // gorhom v5: без этого dynamic sizing добавляет второй snap по контенту (баг «в потолок»).
        enableDynamicSizing={false}
        enablePanDownToClose
        // D-160: ушла со стены, не нажав «Оплатить».
        onDismiss={() => {
          if (noCredits) paywall.closed();
          setExternalPending(false);
        }}
        backdropComponent={renderBackdrop}
        handleIndicatorStyle={styles.indicator}
        backgroundStyle={styles.bg}
      >
        <BottomSheetScrollView
          contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + space.lg }]}
          showsVerticalScrollIndicator={false}
        >
          <Text style={styles.title} numberOfLines={1}>
            {stage === 'done' ? 'Вот как это на тебе' : 'Примерка образа'}
          </Text>

          {stage !== 'done' && steps.length > 0 ? (
            <View style={styles.stepsRow}>
              {steps.map((s, i) => {
                const isDone = stage === 'busy' && i + 1 < doneStep;
                const isCurrent = stage === 'busy' && i + 1 === doneStep;
                return (
                  <Fragment key={`${s}-${i}`}>
                    {i > 0 ? (
                      <Ionicons name="chevron-forward" size={12} color={color.muted} />
                    ) : null}
                    <View
                      style={[
                        styles.stepChip,
                        isDone ? styles.stepChipDone : null,
                        isCurrent ? styles.stepChipCurrent : null,
                      ]}
                    >
                      {isDone ? (
                        <Ionicons name="checkmark" size={12} color={color.accentDeep} />
                      ) : null}
                      <Text
                        style={[styles.stepChipText, isCurrent ? styles.stepChipTextCurrent : null]}
                      >
                        {tryonSlotLabel(s)}
                      </Text>
                    </View>
                  </Fragment>
                );
              })}
            </View>
          ) : null}

          <View style={styles.heroWrap}>
            {stage === 'done' && resultUri ? (
              // Пинч-зум результата — разглядеть посадку двумя пальцами (как в одиночной примерке).
              <PinchZoom style={styles.hero}>
                <Img
                  uri={resultUri}
                  style={StyleSheet.absoluteFill}
                  recyclingKey={`look-tryon-${lookId}`}
                />
              </PinchZoom>
            ) : stage === 'busy' && body != null ? (
              <Img uri={body.uri} style={styles.hero} recyclingKey="look-tryon-body" />
            ) : (
              <View style={[styles.hero, styles.heroPlaceholder]}>
                <Ionicons name="person-outline" size={44} color={color.muted} />
                <Text style={styles.placeholderText}>
                  Сюда встанет твоё фото — в полный рост, анфас, при хорошем свете.
                </Text>
              </View>
            )}
            {stage === 'done' && resultUri ? (
              <View style={styles.chip} pointerEvents="none">
                <Ionicons name="body-outline" size={13} color={color.onAccent} />
                <Text style={styles.chipText}>Примерка</Text>
              </View>
            ) : null}
            {stage === 'busy' ? (
              <View style={styles.busy} pointerEvents="none">
                <ActivityIndicator color={color.white} />
                {/* Счётчик втянут в строку прогресса, а не живёт отдельной: он говорит то же
                    самое («идём по цепочке»), а четыре текстовых строки в оверлее ожидания —
                    уже стена (owner 2026-08-01). */}
                <Text style={styles.busyText} accessibilityLiveRegion="polite">
                  {stepText}
                  {progress != null ? (
                    <Text style={styles.busyCounter}>
                      {'  '}
                      {progress.step} из {progress.total}
                    </Text>
                  ) : null}
                </Text>
                {/* owner 2026-08-16: под строкой прогресса не остаётся НИЧЕГО. Здесь жили три
                    текста — гарантия «не спишем», ожидательная приятность (WaitingLine) и
                    «обычно это пара минут»; поверх собственного фото это читалось стеной поверх
                    лица. Факты не потерялись: про списание говорит экран отказа («Попытка не
                    потратилась»), про длительность — сам счётчик шагов. */}
              </View>
            ) : null}
          </View>

          {error ? <Text style={styles.error}>{error}</Text> : null}

          {stage === 'done' && failedSlot != null ? (
            <Text style={styles.partialNote}>
              {tryonSlotLabel(failedSlot)} надеть не получилось — вот образ без этой вещи.
              Попытка не потратилась.
            </Text>
          ) : null}

          {noCredits ? (
            // D-55: zero-состояние кошелька ОБРАЗОВ. Android — пакеты луков + оплата (внешний
            // браузер ЮKassa); iOS — payments-стаб (paymentsAvailable=false) → только текст.
            <View style={styles.zero}>
              {/* Когда результат УЖЕ куплен и показан выше, голое «примерки закончились» читается
                  как «ты потеряла деньги»: человек нажал примерить, получил кассу и не связал её
                  с картинкой над ней (инцидент 2026-08-01 — две попытки подряд в 402 через пять
                  минут после успешной примерки). Сначала говорим, что купленное на месте. */}
              <Text style={styles.zeroTitle}>
                {resultUri ? 'Это была последняя примерка' : 'Примерки образов закончились'}
              </Text>
              {resultUri ? (
                <Text style={styles.zeroSaved}>
                  Результат выше сохранён — он останется на образе и никуда не денется.
                </Text>
              ) : null}
              {/* Пакетов образов на витрине может не быть: с доступом на 30 дней их убрали
                  (волна 6, 1.2), и без этой проверки кнопка «Выбери пакет» висела мёртвой. */}
              {paymentsAvailable && billing?.enabled && lookPacks.length > 0 ? (
                <>
                  <View style={styles.packs}>
                    {lookPacks.map((p) => (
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
                        ? `Оплатить ${
                            billing.products.find((p) => p.key === pack)?.price_rub ?? ''
                          } ₽`
                        : 'Выбери пакет'
                    }
                    onPress={() => void buy()}
                    loading={buying}
                    disabled={buying || !pack}
                  />
                  <Text style={styles.costNote}>
                    Оплата в браузере на защищённой странице ЮKassa. Баланс обновится сам.
                  </Text>
                </>
              ) : (
                <Text style={styles.costNote}>Новые примерки образов появятся позже.</Text>
              )}
            </View>
          ) : (
            <>
              {stage === 'idle' ? (
                <Text style={styles.costNote}>
                  Спишется 1 примерка, только если образ соберётся целиком.
                </Text>
              ) : null}

              {stage === 'idle' ? (
                <Button label="Выбрать фото" onPress={() => void pickAndRun()} />
              ) : null}
              {stage === 'done' ? (
                <Button label="Другое фото" onPress={() => void pickAndRun()} />
              ) : null}
            </>
          )}
          {stage === 'failed' ? (
            <Button
              label={body != null ? 'Попробовать ещё раз' : 'Выбрать фото'}
              onPress={() => void retry()}
            />
          ) : null}
        </BottomSheetScrollView>
      </BottomSheetModal>
    );
  },
);

const styles = StyleSheet.create({
  bg: { backgroundColor: color.bg },
  indicator: { backgroundColor: color.line, width: 40 },
  content: { paddingHorizontal: space.gutter, paddingTop: 4, gap: 14 },
  title: { fontFamily: font.display, fontSize: 22, letterSpacing: -0.6, color: color.ink },
  stepsRow: { flexDirection: 'row', alignItems: 'center', gap: 6, flexWrap: 'wrap' },
  stepChip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    backgroundColor: color.accentTint,
    borderRadius: radius.pill,
    paddingVertical: 5,
    paddingHorizontal: 12,
  },
  stepChipDone: { backgroundColor: color.surface, borderWidth: 1, borderColor: color.line },
  stepChipCurrent: { backgroundColor: color.primaryDeep },
  stepChipText: { fontFamily: font.semibold, fontSize: 12, color: color.accentDeep },
  stepChipTextCurrent: { color: color.onAccent },
  heroWrap: { borderRadius: radius.lg, overflow: 'hidden', backgroundColor: color.surfaceSunk },
  hero: { width: '100%', aspectRatio: 3 / 4 },
  heroPlaceholder: {
    alignItems: 'center',
    justifyContent: 'center',
    gap: 12,
    borderRadius: radius.lg,
    borderWidth: 1.5,
    borderStyle: 'dashed',
    borderColor: color.line,
    paddingHorizontal: space.xl,
  },
  placeholderText: {
    fontFamily: font.medium,
    fontSize: 13,
    lineHeight: 19,
    color: color.muted,
    textAlign: 'center',
  },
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
    paddingHorizontal: space.lg,
    backgroundColor: 'rgba(31,25,30,0.55)',
  },
  busyText: { color: color.white, fontFamily: font.semibold, fontSize: 15 },
  busyCounter: { color: color.onDeepMuted, fontFamily: font.semibold, fontSize: 13 },
  error: { fontFamily: font.medium, fontSize: 14, lineHeight: 20, color: color.accentDeep },
  partialNote: { fontFamily: font.medium, fontSize: 13, lineHeight: 19, color: color.ink },
  costNote: { fontFamily: font.medium, fontSize: 13, lineHeight: 19, color: color.ink },
  note: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.muted },
  // D-55 zero-состояние кошелька ОБРАЗОВ: компактная касса (зеркало TryOnSheet).
  zero: { gap: 10 },
  zeroTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  /* Успокаивающая строка под заголовком кассы: набрана ink, а не muted — это не сноска,
     а ответ на главный страх человека в этот момент («деньги ушли впустую»). */
  zeroSaved: { fontFamily: font.regular, fontSize: 13, lineHeight: 19, color: color.ink },
  packs: { flexDirection: 'row', gap: 8 },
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
