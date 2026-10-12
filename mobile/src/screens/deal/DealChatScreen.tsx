import { Ionicons } from '@expo/vector-icons';
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { useFocusEffect, useIsFocused, useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  AppState,
  FlatList,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { getChat, sendChat, sendChatPhoto } from '../../api/chat';
import { reportUser } from '../../api/users';
import type { UserReportReason } from '../../api/users';
import type { PhotoFile } from '../../api/items';
import {
  cancelDeal,
  disputeDeal,
  getDealPartner,
  giverConfirm,
  markChatRead,
  postDispute,
  receiverConfirm,
} from '../../api/deals';
import { ChatBubble } from '../../components/deals/ChatBubble';
import { ChatPhotoActionsSheet } from '../../components/deals/ChatPhotoActionsSheet';
import { ChatPhotoSourceSheet } from '../../components/deals/ChatPhotoSourceSheet';
import { ChatPhotoViewer } from '../../components/deals/ChatPhotoViewer';
import { ReportUserSheet } from '../../components/profile/ReportUserSheet';
import { DealActionBar } from '../../components/deals/DealActionBar';
import { PartnerSheet } from '../../components/deals/PartnerSheet';
import { PostDisputeSheet } from '../../components/deals/PostDisputeSheet';
import type { PartnerSheetHandle } from '../../components/deals/PartnerSheet';
import { ConditionConfirmSheet } from '../../components/deals/ConditionConfirmSheet';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { Img } from '../../components/ui/Img';
import {
  loadHidden,
  loadRevealedAt,
  newClientMessageId,
  resetRevealed,
  saveHidden,
  saveRevealedAt,
} from '../../lib/chatPhotoState';
import {
  cancelCopy,
  chatReceipt,
  closedChatLine,
  dealExposesPartner,
  dealRole,
  dealStatusLabel,
  isChatWritable,
  mergeFreshPage,
  newestPartnerMessageId,
  statusChip,
} from '../../lib/deal';
import { trustLine } from '../../lib/format';
import { chatOpenProps, OnceLatch, openKey } from '../../lib/funnelEvents';
import { haptics } from '../../lib/haptics';
import { pickChatPhotos } from '../../lib/pickChatPhoto';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useChatBridge } from '../../store/chat';
import { useDeals } from '../../store/deals';
import { holdReload } from '../../store/fullScreen';
import { usePoints } from '../../store/points';
import { useAndroidKeyboardHeight } from '../../lib/useAndroidKeyboardHeight';
import { useProfile } from '../../store/profile';
import { useToast } from '../../store/toast';
import { color, font, radius, space } from '../../theme';
import type { ChatMessage, CounterpartyProfile, Deal } from '../../types/deal';

/** Вертикальные поля бублика ввода — живут на обёртке (см. комментарий у inputWrap). */
const INPUT_PAD_V = 11;
/** Строка задана ЯВНО, а не отдана шрифту: от неё считаются обе границы роста, и без неё
 *  «сколько строк влезает» плавало бы между платформами и менялось от любой правки кегля. */
const INPUT_LINE_H = 20;
/** Максимум — пять строк; дальше поле не растёт, а текст внутри прокручивается. Больше отдавать
 *  нельзя: композер уже стоит над клавиатурой и съедает переписку, ради которой экран открыт. */
const INPUT_MAX_LINES = 5;
const INPUT_MIN_H = INPUT_LINE_H;
const INPUT_MAX_H = INPUT_LINE_H * INPUT_MAX_LINES;

type Nav = NativeStackNavigationProp<RootStackParamList, 'DealChat'>;

/** `client:chat_open` — один раз на маршрут и сделку (`funnelEvents.OnceLatch`). */
const chatOpens = new OnceLatch();

/** Merge a message newest-first, de-duplicated by id (WS echo + POST response converge). */
function mergeNewest(list: ChatMessage[], msg: ChatMessage): ChatMessage[] {
  if (list.some((m) => m.id === msg.id)) return list;
  return [msg, ...list];
}

/** Оптимистичный пузырь фото (D-80). Отрицательный id — гарантированно свободный (серверные
 *  всегда положительные), по нему же строка заменяется на серверную после ответа. Без него экран
 *  замирает на секунды аплоада, и человек жмёт отправку второй раз. */
function optimisticPhoto(uri: string, tempId: number): ChatMessage {
  return {
    id: tempId,
    sender_id: -1, // не системное; настоящий sender подставится вместе с серверной строкой
    text: null,
    created_at: new Date().toISOString(),
    image_status: 'ready',
    image_url: null,
    image_w: null,
    image_h: null,
    image_blurhash: null,
    pending: { uri, failed: false },
  };
}

export function DealChatScreen() {
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'DealChat'>>();
  const { deal: initialDeal } = route.params;
  const routeKey = route.key;
  const insets = useSafeAreaInsets();

  // Высота клавиатуры на Android (edge-to-edge: окно не ужимается, KAV там пустышка) — см. хук.
  const kbHeight = useAndroidKeyboardHeight();
  const userId = useProfile((s) => s.userId);
  const showToast = useToast((s) => s.show);
  const refreshPoints = usePoints((s) => s.refresh);

  const [deal, setDeal] = useState<Deal>(initialDeal);
  const [partner, setPartner] = useState<CounterpartyProfile | null>(null);
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  // Список перевёрнут: смещение 0 — самое новое сообщение внизу.
  const listRef = useRef<FlatList<ChatMessage>>(null);
  /** Своё только что отправленное должно быть видно, даже если человек листал историю выше
   *  (owner 26.09: «нет скрола к последнему сообщению после отправки»). */
  const scrollToNewest = useCallback(() => {
    requestAnimationFrame(() => listRef.current?.scrollToOffset({ offset: 0, animated: true }));
  }, []);
  const [reminderText, setReminderText] = useState<string | null>(null);
  // D-174: знак собеседника из WS `deal:read`. Флаги истории приезжают в самих сообщениях, а
  // этот знак добавляет живые сдвиги поверх них; назад он не ходит (берём максимум).
  const [partnerReadUpTo, setPartnerReadUpTo] = useState(0);
  const isFocused = useIsFocused();
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  /** До какого сообщения мой знак уже отправлен — чтобы не слать одно и то же на каждый рендер. */
  const markedUpTo = useRef(0);
  const [text, setText] = useState('');
  const [sending, setSending] = useState(false);
  const [busy, setBusy] = useState(false);
  // D-80. `revealedAt` — когда впервые раскрыли кадр в этой сделке: всё, что пришло ПОЗЖЕ,
  // показывается сразу, а история остаётся свёрнутой по одному. `revealedIds` — раскрытые
  // вручную. `hidden` — убранные с глаз. Остальное — что сейчас открыто поверх экрана.
  const [revealedAt, setRevealedAt] = useState<string | null>(null);
  const [revealedIds, setRevealedIds] = useState<Set<number>>(new Set());
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [viewer, setViewer] = useState<ChatMessage | null>(null);
  const [actionsFor, setActionsFor] = useState<ChatMessage | null>(null);
  const [reportFor, setReportFor] = useState<ChatMessage | null>(null);
  const [reporting, setReporting] = useState(false);
  // Файлы отправляемых кадров: ключ — временный id пузыря. Нужны для повтора после ошибки, и
  // client_message_id живёт здесь же — он обязан пережить ретрай, иначе сервер не распознает
  // повтор и создаст второе сообщение.
  const outbox = useRef(new Map<number, { file: PhotoFile; clientId: string }>());
  const tempId = useRef(-1);
  const loadingMore = useRef(false);
  const photoSourceRef = useRef<BottomSheetModal>(null);
  const photoActionsRef = useRef<BottomSheetModal>(null);
  const reportRef = useRef<BottomSheetModal>(null);
  const disputeRef = useRef<BottomSheetModal>(null);
  const cancelRef = useRef<BottomSheetModal>(null);
  const conditionRef = useRef<BottomSheetModal>(null); // D-54: «Вещь как на фото?»
  const postDisputeRef = useRef<BottomSheetModal>(null); // D-59: «Вещь не получена?»
  const partnerRef = useRef<PartnerSheetHandle>(null);

  const role = dealRole(deal, userId);
  const writable = isChatWritable(deal.status);

  // Аналитика v2, волна 2: открытие чата сделки со стороной — одно на открытие экрана; возврат
  // с профиля собеседника или из фото не повторяет его. Роли нет, пока профиль не загрузился, —
  // ждём её, а не шлём событие без роли (бэк его уронил бы). Ни id сделки, ни текста в props нет.
  useEffect(() => {
    const props = chatOpenProps(role);
    if (props != null && chatOpens.take(openKey(routeKey, deal.id))) {
      track('client:chat_open', props);
    }
  }, [role, routeKey, deal.id]);
  // Список перевёрнут: [0] — самое новое. Пока лента не пришла, считаем, что исход назовёт
  // системное сообщение: короткая строка не мигнёт длинной на каждом открытии.
  const closedLine = closedChatLine({
    status: deal.status,
    role,
    partnerName: partner?.name,
    settledBy: deal.settled_by,
    lastIsSystem: messages == null || (messages[0] != null && messages[0].sender_id == null),
  });
  // D-40: в REQUESTED/CANCELLED ручка партнёра отвечает 404 ПО КОНТРАКТУ. Держим булево, а не
  // сам статус, в зависимостях эффекта ниже: AGREED → GIVER_CONFIRMED → COMPLETED его не меняют,
  // то есть перезапроса на каждом шаге сделки не будет.
  const partnerVisible = dealExposesPartner(deal.status);

  // D-110: пока этот экран в фокусе — сделка считается читаемой прямо сейчас. Флаг гасит тост и
  // счётчик по её сообщениям (useRealtime). Отметка прочтения на сервер — эффектом ниже.
  //
  // Скролла до конца не требуем: список инвертированный, новейшее сообщение и так первое видимое
  // при открытии. «Прочитано = открыл» — то же поведение, что во всех мессенджерах, которыми
  // аудитория пользуется; попытка быть умнее оставила бы счётчик гореть там, где человек ждёт,
  // что он погаснет.
  useFocusEffect(
    useCallback(() => {
      useChatBridge.getState().setActiveDeal(deal.id);
      useDeals.getState().clearUnread(deal.id); // гасим сразу, не дожидаясь следующего GET /deals
      return () => useChatBridge.getState().setActiveDeal(null);
    }, [deal.id]),
  );

  // D-174: собеседник видит галки, поэтому знак ставим по ОТРИСОВАННОМУ сообщению собеседника
  // (`up_to`) и только пока экран на виду: в фокусе навигации и приложение не свёрнуто. Раньше
  // отметка уходила на фокусе вслепую, до загрузки истории, — для счётчика это было безвредно, а
  // галкой стало бы «прочитала» про сообщение, которого на экране не было (блокер BA).
  // Входящее при открытом чате двигает знак здесь же: без этого отправитель видел бы одну
  // галку, пока его читают живьём.
  const newestPartnerId = useMemo(
    () => newestPartnerMessageId(messages, userId),
    [messages, userId],
  );
  useEffect(() => {
    if (!isFocused || !appActive || newestPartnerId == null) return;
    if (newestPartnerId <= markedUpTo.current) return;
    const upTo = newestPartnerId;
    markChatRead(deal.id, upTo)
      .then(() => {
        markedUpTo.current = Math.max(markedUpTo.current, upTo);
      })
      .catch(() => undefined); // best-effort: сбой не ломает чтение чата, повторим на следующем
  }, [deal.id, isFocused, appActive, newestPartnerId]);

  // Возврат из фона с открытым чатом: сокет за это время мог рваться, и ни новые сообщения, ни
  // `deal:read` не дошли (гейт BA). Догоняем первой страницей — только новое и поставленные
  // галки (`mergeFreshPage`), уже показанные строки и фото не трогаем.
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      const active = next === 'active';
      setAppActive(active);
      if (!active) return;
      getChat(deal.id)
        .then((page) => setMessages((cur) => (cur == null ? cur : mergeFreshPage(cur, page))))
        .catch(() => undefined);
    });
    return () => sub.remove();
  }, [deal.id]);

  // Первая страница чата. Отдельным эффектом от профиля партнёра ниже, а не одним на двоих:
  // условие показа профиля зависит от статуса, а перечитывать из-за смены статуса ещё и переписку
  // незачем.
  useEffect(() => {
    let alive = true;
    getChat(deal.id)
      .then((page) => alive && setMessages(page))
      .catch(() => alive && setMessages([]));
    return () => {
      alive = false;
    };
  }, [deal.id]);

  // Профиль второй стороны (D-40) — чтобы в шапке было видно, с кем встречаешься. Запрашиваем
  // только там, где сервер его отдаёт: в отменённой сделке (её открывают из истории) и в ещё не
  // принятой заявке ответ — гарантированный 404, и раньше мы честно ходили за ним каждый раз.
  //
  // На отказ по-прежнему падаем в `null`: это не только сеть — партнёр мог быть удалён, а гонка
  // «статус уехал, пока летел запрос» никуда не делась. Шапка без партнёра рисует «Сделка», всё
  // остальное (жалоба, шторка профиля, имя в панели действий) уже под `partner?.`.
  //
  // Ветку «статус не раскрывает» намеренно НЕ обнуляем: если сделку отменили при открытом чате,
  // имя в шапке остаётся на месте — оно и было там секунду назад, мигать им незачем.
  useEffect(() => {
    if (!partnerVisible) return;
    let alive = true;
    getDealPartner(deal.id)
      .then((p) => alive && setPartner(p))
      .catch(() => alive && setPartner(null));
    return () => {
      alive = false;
    };
  }, [deal.id, partnerVisible]);

  // D-80: локальное состояние показа кадров. Пока не загрузилось — считаем «не раскрывала»,
  // то есть деградируем в сторону защиты, а не наоборот.
  useEffect(() => {
    let alive = true;
    void loadRevealedAt(deal.id).then((v) => alive && setRevealedAt(v));
    void loadHidden(deal.id).then((v) => alive && setHidden(v));
    return () => {
      alive = false;
    };
  }, [deal.id]);

  // Subscribe to the WS bridge directly (external store) and set state in the callback —
  // a new message for THIS deal merges (de-duped vs our own POST echo); a status change
  // reflects + refreshes held points (burn on completion).
  useEffect(() => {
    return useChatBridge.subscribe((state, prev) => {
      const m = state.message;
      if (m && m !== prev.message && m.dealId === deal.id) {
        setMessages((cur) => mergeNewest(cur ?? [], m.msg));
      }
      const s = state.status;
      if (s && s !== prev.status && s.dealId === deal.id) {
        setDeal((d) => ({ ...d, status: s.status }));
        void refreshPoints();
      }
      const r = state.reminder;
      if (r && r !== prev.reminder && r.dealId === deal.id) {
        setReminderText(r.text);
      }
      const rd = state.read;
      if (rd && rd !== prev.read && rd.dealId === deal.id) {
        setPartnerReadUpTo((cur) => Math.max(cur, rd.upTo));
      }
    });
  }, [deal.id, refreshPoints]);

  const loadMore = useCallback(() => {
    const oldest = messages?.at(-1)?.id;
    if (loadingMore.current || oldest == null) return;
    loadingMore.current = true;
    getChat(deal.id, oldest)
      .then((older) => {
        if (older.length > 0) {
          setMessages((cur) => {
            const seen = new Set((cur ?? []).map((m) => m.id));
            return [...(cur ?? []), ...older.filter((m) => !seen.has(m.id))];
          });
        }
      })
      .catch(() => undefined)
      .finally(() => {
        loadingMore.current = false;
      });
  }, [deal.id, messages]);

  // Занятость для автоприменения OTA (`lib/otaReload.ts` → `store/fullScreen.ts`). Черновика у
  // чата нет ни в хранилище, ни на сервере: перезагрузка стирает набранное молча, без ошибки на
  // экране. Поле не чистится и на время отправки (`setText('')` стоит в ветке успеха), поэтому
  // одна эта метка закрывает и «пишет», и «отправляет».
  const hasDraft = text.trim().length > 0;
  useEffect(() => (hasDraft ? holdReload('chat-draft') : undefined), [hasDraft]);

  const onSend = useCallback(() => {
    const body = text.trim();
    if (!body || sending) return;
    setSending(true);
    sendChat(deal.id, body)
      .then((msg) => {
        setMessages((cur) => mergeNewest(cur ?? [], msg));
        setText('');
        scrollToNewest();
      })
      .catch((e: unknown) => {
        showToast(e instanceof ApiClientError ? e.message : 'Сообщение не отправилось.');
      })
      .finally(() => setSending(false));
  }, [deal.id, text, sending, showToast, scrollToNewest]);

  /** Отправить один кадр. Общий путь для первой попытки и для ретрая — поэтому client_message_id
   *  берётся из outbox, а не генерируется здесь: повтор обязан прийти с тем же идентификатором. */
  const uploadPhoto = useCallback(
    (localId: number) => {
      const entry = outbox.current.get(localId);
      if (!entry) return;
      setMessages((cur) =>
        (cur ?? []).map((m) =>
          m.id === localId && m.pending ? { ...m, pending: { ...m.pending, failed: false } } : m,
        ),
      );
      sendChatPhoto(deal.id, entry.file, entry.clientId)
        .then((saved) => {
          outbox.current.delete(localId);
          // Заменяем временный пузырь серверной строкой на его месте — порядок в ленте не
          // прыгает. Если WS-эхо уже добавило ту же строку, второй копии не появится.
          setMessages((cur) => {
            const list = (cur ?? []).filter((m) => m.id !== localId);
            return list.some((m) => m.id === saved.id) ? list : [saved, ...list];
          });
        })
        .catch(() => {
          setMessages((cur) =>
            (cur ?? []).map((m) =>
              m.id === localId && m.pending ? { ...m, pending: { ...m.pending, failed: true } } : m,
            ),
          );
        });
    },
    [deal.id],
  );

  const onPickPhotos = useCallback(
    (source: 'gallery' | 'camera') => {
      photoSourceRef.current?.dismiss();
      void pickChatPhotos(source)
        .then(({ photos, skippedBig }) => {
          if (skippedBig) showToast('Фото слишком большое. Нужно до 8 МБ.');
          for (const file of photos) {
            const localId = tempId.current--;
            outbox.current.set(localId, { file, clientId: newClientMessageId() });
            setMessages((cur) => [optimisticPhoto(file.uri, localId), ...(cur ?? [])]);
            uploadPhoto(localId);
          }
          if (photos.length > 0) scrollToNewest();
        })
        .catch(() => showToast('Не получилось открыть фото.'));
    },
    [showToast, uploadPhoto, scrollToNewest],
  );

  const onReveal = useCallback(
    (msg: ChatMessage) => {
      haptics.tick();
      setRevealedIds((cur) => new Set(cur).add(msg.id));
      // Отметку времени ставим ОДИН раз — на первом раскрытии. Дальше она уже не двигается,
      // иначе каждый тап задирал бы порог и «показывать новые сразу» никогда бы не наступало.
      setRevealedAt((cur) => {
        if (cur) return cur;
        const now = new Date().toISOString();
        void saveRevealedAt(deal.id, now);
        return now;
      });
    },
    [deal.id],
  );

  const onHidePhoto = useCallback(() => {
    const msg = actionsFor;
    photoActionsRef.current?.dismiss();
    if (!msg) return;
    if (msg.pending) {
      // Неотправленный кадр не «скрывают», а убирают совсем — на сервере его нет.
      outbox.current.delete(msg.id);
      setMessages((cur) => (cur ?? []).filter((m) => m.id !== msg.id));
      return;
    }
    setHidden((cur) => {
      const next = new Set(cur).add(msg.id);
      void saveHidden(deal.id, next);
      return next;
    });
  }, [actionsFor, deal.id]);

  const onSubmitReport = useCallback(
    (reason: UserReportReason, note?: string) => {
      const msg = reportFor;
      const target = partner?.id;
      if (!msg || target == null) return;
      setReporting(true);
      reportUser(target, reason, note, msg.id)
        .then(() => {
          reportRef.current?.dismiss();
          setReportFor(null);
          showToast('Жалоба отправлена модератору. Фото скрыто.');
          // Сворачиваем ленту обратно: следующие кадры от этого собеседника снова откроются
          // только по тапу. Точечный ответ на «сначала бирка, потом непристойность».
          setRevealedAt(null);
          setRevealedIds(new Set());
          void resetRevealed(deal.id);
          // Перезапрашиваем страницу — сервер уже отдаёт этот кадр как hidden.
          getChat(deal.id)
            .then((page) => setMessages(page))
            .catch(() => undefined);
        })
        .catch((e: unknown) => {
          showToast(e instanceof ApiClientError ? e.message : 'Жалоба не отправилась.');
        })
        .finally(() => setReporting(false));
    },
    [deal.id, partner?.id, reportFor, showToast],
  );

  const runAction = useCallback(
    (fn: (id: number) => Promise<Deal>) => {
      setBusy(true);
      fn(deal.id)
        .then((updated) => {
          // Action responses omit item_title/photo/created_at (the client holds them) — keep the
          // existing display fields so the now-prominent header strip doesn't blank out.
          setDeal((d) => ({
            ...updated,
            item_title: updated.item_title ?? d.item_title,
            item_photo_url: updated.item_photo_url ?? d.item_photo_url,
            created_at: updated.created_at ?? d.created_at,
          }));
          void refreshPoints();
        })
        .catch((e: unknown) => {
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
        })
        .finally(() => setBusy(false));
    },
    [deal.id, refreshPoints, showToast],
  );

  const onDisputeConfirm = useCallback(() => {
    disputeRef.current?.dismiss();
    runAction(disputeDeal);
  }, [runAction]);

  const onCancelConfirm = useCallback(() => {
    cancelRef.current?.dismiss();
    runAction(cancelDeal);
  }, [runAction]);

  // Роль в чип и подпись: «Забрала» розой у получательницы, «Отдала» зелёным у отдающей
  // (favorites-2026-09-15 §4б), та же таблица, что в строке списка.
  const chip = statusChip(deal.status, role);
  const cc = role ? cancelCopy(deal, role) : { title: '', body: '' };

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      {/* Header (ux-gate, D-40 / B-20): a clean messenger identity row — WHO you're meeting +
          status. The item is a distinct context strip below, so the round avatar and the item
          photo never stack into the «two crooked circles» of the old two-band header. */}
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} hitSlop={10} style={styles.back}>
          <Text style={styles.backGlyph}>‹</Text>
        </Pressable>
        {partner ? (
          <Pressable
            style={styles.identity}
            onPress={() => partnerRef.current?.open()}
            accessibilityRole="button"
            accessibilityLabel="Профиль участника"
          >
            {partner.avatar_url && !partner.is_deleted ? (
              <Img uri={partner.avatar_url} style={styles.avatar} recyclingKey={String(partner.id)} />
            ) : (
              <View style={[styles.avatar, styles.avatarEmpty]}>
                <Text style={styles.avatarText}>
                  {(partner.is_deleted ? '?' : (partner.name ?? '?')).slice(0, 1).toUpperCase()}
                </Text>
              </View>
            )}
            <View style={styles.identityText}>
              <Text style={styles.name} numberOfLines={1}>
                {partner.is_deleted ? 'Участник удалён' : (partner.name ?? 'Без имени')}
              </Text>
              {!partner.is_deleted ? (
                <Text style={styles.trust} numberOfLines={1}>
                  {trustLine(partner.rating, partner.deal_count)}
                </Text>
              ) : null}
            </View>
          </Pressable>
        ) : (
          <Text style={styles.headerTitle} numberOfLines={1}>
            Сделка
          </Text>
        )}
        <View style={[styles.chip, { backgroundColor: chip.bg }]}>
          <Text style={[styles.chipText, { color: chip.fg }]}>
            {dealStatusLabel(deal.status, role)}
          </Text>
        </View>
      </View>

      {/* Item context strip — «about this item», demoted below the identity. Rounded-rect thumb
          (not a circle) in its own sunk band, visually separate from the avatar above. */}
      <View style={styles.itemBar}>
        {deal.item_photo_url ? (
          <Img uri={deal.item_photo_url} style={styles.thumb} />
        ) : (
          <View style={[styles.thumb, styles.thumbEmpty]} />
        )}
        <Text style={styles.itemTitle} numberOfLines={1}>
          {deal.item_title ?? 'Вещь'}
        </Text>
      </View>

      {/* paddingBottom на Android поднимает всю связку «список + панель действий + поле ввода»
          ровно на высоту клавиатуры. Вычитаем insets.bottom: поле ввода уже отбито на эту
          величину от нижнего края, а под открытой клавиатурой полоса навигации перекрыта, и без
          вычитания над клавиатурой висела бы пустая полоса. */}
      <KeyboardAvoidingView
        style={[styles.flex, { paddingBottom: Math.max(kbHeight - insets.bottom, 0) }]}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        // 0, а НЕ insets.top: KeyboardAvoidingView считает отступ от СВОЕЙ абсолютной позиции на
        // экране (`frame.y`), а он и так уже включает верхний инсет, нашу шапку и полосу вещи —
        // обе рисуются ВЫШЕ этого компонента. Прежние `insets.top + 8` учитывали верх второй раз,
        // и поле ввода вставало над клавиатурой с полосой пустоты (owner на живом iPhone,
        // 2026-08-21). Оффсет нужен только когда KAV оборачивает и шапку тоже.
        keyboardVerticalOffset={0}
      >
        {messages === null ? (
          <View style={styles.center}>
            <ActivityIndicator color={color.primary} />
          </View>
        ) : (
          <FlatList
            ref={listRef}
            data={messages}
            inverted
            keyExtractor={(m) => String(m.id)}
            extraData={partnerReadUpTo}
            renderItem={({ item }) => {
              const mine = item.pending != null || (item.sender_id != null && item.sender_id === userId);
              return (
                <ChatBubble
                  msg={item}
                  mine={mine}
                  // Кадр показан, если: он мой, его раскрыли вручную, или он пришёл уже после
                  // того, как собеседник был принят (см. revealedAt).
                  revealed={
                    revealedIds.has(item.id) ||
                    (revealedAt != null && item.created_at > revealedAt)
                  }
                  locallyHidden={hidden.has(item.id)}
                  onReveal={() => onReveal(item)}
                  onUnhide={(m) =>
                    setHidden((cur) => {
                      const next = new Set(cur);
                      next.delete(m.id);
                      void saveHidden(deal.id, next);
                      return next;
                    })
                  }
                  onOpen={setViewer}
                  onLongPress={(m) => {
                    haptics.tick();
                    Keyboard.dismiss();
                    setActionsFor(m);
                    photoActionsRef.current?.present();
                  }}
                  onRetry={(m) => uploadPhoto(m.id)}
                  receipt={chatReceipt(item, { userId, status: deal.status, partnerReadUpTo })}
                />
              );
            }}
            contentContainerStyle={styles.list}
            onEndReached={loadMore}
            onEndReachedThreshold={0.4}
            // Owner 2026-07-25 (#8): «interactive» на inverted-списке + KeyboardAvoidingView не
            // ловил свайп вниз → клава не смахивалась. «on-drag» гасит её на ЛЮБОМ протяге списка
            // (как в Telegram/WhatsApp) — кроссплатформенно (Android «interactive» и не поддерживал).
            keyboardDismissMode="on-drag"
          />
        )}

        {role ? (
          <DealActionBar
            deal={deal}
            role={role}
            busy={busy}
            reminderText={reminderText}
            partnerName={partner?.name}
            // #32: «Я отдала»/«Я забрала» is the 72h-metric target action — give the tap a weighty
            // land instead of a mute bar swap. (The full-screen «вещь дома» moment #13 is owner-owned.)
            // Owner 2026-07-25 (#10): гасим клавиатуру ДО показа любой шторки действия — иначе
            // лист (напр. «Есть проблема») презентился ПОД открытой клавиатурой и был не виден.
            onGiverConfirm={() => {
              Keyboard.dismiss();
              haptics.commit();
              runAction(giverConfirm);
            }}
            onReceiverConfirm={() => {
              // D-54 (#7): руки честнее фото — короткий вопрос при «Я забрала». Брендовая
              // ЗАКРЫВАЕМАЯ шторка (owner): свайп/фон = передумала, ничего не отправляется.
              Keyboard.dismiss();
              conditionRef.current?.present();
            }}
            onCancel={() => {
              Keyboard.dismiss();
              cancelRef.current?.present();
            }}
            onDispute={() => {
              Keyboard.dismiss();
              disputeRef.current?.present();
            }}
          />
        ) : null}

        {writable ? (
          <View style={[styles.inputRow, { paddingBottom: insets.bottom + 8 }]}>
            {/* Клавиатуру гасим ДО шторки: на этом экране лист уже презентился под ней и был
                не виден (owner 2026-07-25, #10). Повторять ту же ошибку на фото нельзя. */}
            <Pressable
              onPress={() => {
                Keyboard.dismiss();
                haptics.tick();
                photoSourceRef.current?.present();
              }}
              style={styles.attach}
              accessibilityRole="button"
              accessibilityLabel="Отправить фото"
            >
              <Ionicons name="image-outline" size={22} color={color.muted} />
            </Pressable>
            {/* Бублик и его вертикальные поля живут на ОБЁРТКЕ, а не на самом TextInput.
                Высоту НЕ считаем вручную. Так было: `height` ставился на само поле из
                `onContentSizeChange` — и поле запирало само себя. У многострочного TextInput с
                жёсткой высотой iOS возвращает в `contentSize` высоту РАМКИ, а не текста, так
                что новое значение приходило равным старому и рост вставал на первой строке
                (owner на живом устройстве 2026-08-21: «он не растёт»).
                Теперь поле не ограничено ничем и растёт само, а границы держит обёртка. */}
            <View style={styles.inputWrap}>
              <TextInput
                style={styles.input}
                value={text}
                onChangeText={setText}
                placeholder="Сообщение…"
                placeholderTextColor={color.muted}
                multiline
                maxLength={2000}
              />
            </View>
            <Pressable
              onPress={onSend}
              disabled={!text.trim() || sending}
              style={[styles.send, !text.trim() || sending ? styles.sendOff : null]}
            >
              <Text style={styles.sendGlyph}>↑</Text>
            </Pressable>
          </View>
        ) : (
          <View style={[styles.closed, { paddingBottom: insets.bottom + 8 }]}>
            {/* Исход называет ОДНО место (owner 2026-10-01): системное сообщение в чате или эта
                строка, полоса DealActionBar у закрытых сделок молчит. Правило — `closedChatLine`. */}
            {closedLine ? (
              <Text
                style={[
                  styles.closedText,
                  closedLine.tone === 'give' && styles.closedGive,
                  closedLine.tone === 'take' && styles.closedTake,
                ]}
              >
                {closedLine.text}
              </Text>
            ) : null}
            {/* D-59: пост-спор по авто-закрытой сделке. Кнопка живёт СТРОГО по серверному
                post_dispute_available; копия сдержанная (PM) — без обещаний возврата. */}
            {role === 'receiver' && deal.post_dispute_available ? (
              <Pressable
                onPress={() => postDisputeRef.current?.present()}
                hitSlop={8}
                accessibilityRole="button"
              >
                <Text style={styles.postDisputeLink}>Вещь не получена?</Text>
              </Pressable>
            ) : null}
            {deal.post_dispute_opened_at && !deal.post_dispute_resolved_at ? (
              <Text style={styles.closedText}>Спор на рассмотрении у модератора.</Text>
            ) : null}
            {deal.post_dispute_outcome ? (
              <Text style={styles.closedText}>
                {role === 'receiver' && deal.post_dispute_outcome === 'FRAUD_CONFIRMED'
                  ? 'Спор решён в твою пользу, баллы возвращены.'
                  : role === 'receiver'
                    ? 'Спор рассмотрен: нарушений не найдено.'
                    : 'Спор по сделке рассмотрен модератором.'}
              </Text>
            ) : null}
          </View>
        )}
      </KeyboardAvoidingView>

      <ConditionConfirmSheet
        ref={conditionRef}
        onPick={(ok) => {
          haptics.commit();
          runAction((id) => receiverConfirm(id, ok));
        }}
      />
      <PostDisputeSheet
        ref={postDisputeRef}
        busy={busy}
        onSubmit={(reason) => {
          postDisputeRef.current?.dismiss();
          runAction((id) => postDispute(id, reason));
        }}
      />
      <ConfirmSheet
        ref={disputeRef}
        title="Есть проблема с передачей?"
        body="Спор разбирает модератор. Если это недоразумение, лучше сначала обсудить в чате."
        primaryLabel="Да, открыть спор"
        onConfirm={onDisputeConfirm}
        busy={busy}
      />
      <ConfirmSheet
        ref={cancelRef}
        title={cc.title}
        body={cc.body}
        primaryLabel="Да, отменить"
        onConfirm={onCancelConfirm}
        busy={busy}
      />
      <PartnerSheet
        ref={partnerRef}
        partner={partner}
        onOpenProfile={() => {
          if (partner) nav.navigate('PublicProfile', { userId: partner.id });
        }}
      />

      {/* D-80 — фото в чате */}
      <ChatPhotoSourceSheet
        ref={photoSourceRef}
        onCamera={() => onPickPhotos('camera')}
        onGallery={() => onPickPhotos('gallery')}
      />
      <ChatPhotoActionsSheet
        ref={photoActionsRef}
        mine={actionsFor?.pending != null || actionsFor?.sender_id === userId}
        onHide={onHidePhoto}
        onReport={() => {
          photoActionsRef.current?.dismiss();
          setReportFor(actionsFor);
          reportRef.current?.present();
        }}
      />
      <ChatPhotoViewer
        msg={viewer}
        onClose={() => setViewer(null)}
        onReport={(m) => {
          setViewer(null);
          setReportFor(m);
          reportRef.current?.present();
        }}
      />
      <ReportUserSheet
        ref={reportRef}
        busy={reporting}
        // Из чата предлагаем ещё одну причину — «неприемлемое фото или сообщение». На профиле её
        // нет: там жалуются на человека, а не на кадр, и модератору важно различать.
        chatContext
        onSubmit={onSubmitReport}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  flex: { flex: 1 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: space.md,
    paddingVertical: 8,
  },
  back: { width: 24, height: 28, alignItems: 'center', justifyContent: 'center' },
  backGlyph: { fontFamily: font.regular, fontSize: 30, lineHeight: 32, color: color.ink },
  // Identity row — who you're meeting (tap → profile sheet). Contact-row affordance, no chevron.
  identity: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 10 },
  avatar: { width: 40, height: 40, borderRadius: 20, backgroundColor: color.surfaceSunk },
  avatarEmpty: { backgroundColor: color.accentTint, alignItems: 'center', justifyContent: 'center' },
  avatarText: { fontFamily: font.bold, fontSize: 17, color: color.accentDeep },
  identityText: { flex: 1 },
  name: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  trust: { fontFamily: font.medium, fontSize: 13, color: color.muted, marginTop: 1 },
  headerTitle: { flex: 1, fontFamily: font.semibold, fontSize: 16, color: color.ink },
  chip: { borderRadius: radius.pill, paddingVertical: 4, paddingHorizontal: 10 },
  chipText: { fontFamily: font.semibold, fontSize: 12 },
  // Item context strip — «about this item», demoted below the identity, in its own sunk band.
  itemBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    paddingHorizontal: space.md,
    paddingVertical: 7,
    backgroundColor: color.surfaceSunk,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  thumb: { width: 26, height: 26, borderRadius: radius.sm, backgroundColor: color.surface },
  thumbEmpty: { borderWidth: 1, borderColor: color.line },
  itemTitle: { flex: 1, fontFamily: font.medium, fontSize: 13, color: color.muted },
  list: { paddingHorizontal: space.md, paddingVertical: 12, gap: 1 },
  inputRow: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    gap: 8,
    paddingHorizontal: space.md,
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: color.line,
    backgroundColor: color.bg,
  },
  inputWrap: {
    flex: 1,
    // Границы РОСТА живут здесь, а не на поле: `maxHeight` на самом TextInput раздувает пустое
    // многострочное поле до максимума на iOS (B-36), а `height` ломает его же contentSize.
    // На обёртке это обычное правило раскладки — никаких сюрпризов от текстового поля.
    minHeight: INPUT_MIN_H + INPUT_PAD_V * 2,
    maxHeight: INPUT_MAX_H + INPUT_PAD_V * 2,
    justifyContent: 'flex-start',
    overflow: 'hidden',
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    borderRadius: radius.lg,
    paddingHorizontal: 14,
    paddingVertical: INPUT_PAD_V,
  },
  input: {
    // Никаких ограничений высоты ЗДЕСЬ: поле растёт вслед за текстом само, а min/max держит
    // обёртка (см. её комментарий — оба способа задать высоту на самом TextInput ломаются на iOS
    // по-своему). Вертикальных полей здесь тоже нет: их рисует обёртка, иначе последняя строка
    // ложится на рамку.
    padding: 0,
    textAlignVertical: 'top', // Android: иначе многострочный текст жмётся к центру
    includeFontPadding: false, // Android: лишние поля строки сбивают выравнивание в бублике
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: INPUT_LINE_H,
    color: color.ink,
  },
  // Кнопка фото слева от поля: 44×44 — ровно высота кнопки отправки, поэтому ряд остаётся
  // однострочным, а авто-рост инпута (44–120) не съезжает.
  attach: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  send: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendOff: { opacity: 0.35 },
  sendGlyph: { color: color.white, fontFamily: font.bold, fontSize: 20, lineHeight: 22 },
  closed: {
    paddingHorizontal: space.gutter,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: color.line,
    alignItems: 'center',
  },
  closedText: { fontFamily: font.medium, fontSize: 13, color: color.muted },
  // Тёплая строка завершения (#38): цвет роли, той же парой, что чипы роли и статуса.
  closedGive: { color: color.giveDeep },
  closedTake: { color: color.accentDeep },
  // D-59: сдержанная ссылка (не кнопка-CTA — PM: без обещаний возврата)
  postDisputeLink: { fontFamily: font.semibold, fontSize: 13, color: color.accentDeep, marginTop: 4 },
});
