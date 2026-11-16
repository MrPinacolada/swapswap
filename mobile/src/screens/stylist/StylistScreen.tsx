/**
 * Нить — ИИ-стилист (SWAP 2.0, волна 4, `18-wave4-spec.md` шаг 6; холст 12-серии v95).
 *
 * Корневой стек без таб-бара. Лента — перевёрнутый список, новые снизу, разделители дней (12о).
 * Ответ Нити: до трёх пузырей «почему так», ряд плиток образов с «Не очень» и ♥, строка магазина,
 * чипы уточнений над полем. Состояния: думает (12а) → «Дольше обычного» (12а′) → «Не получилось
 * ответить · Повторить» (12к); без связи — вопрос в очереди (12л); «Сервисы за рубежом» выключены —
 * вместо поля «Включить» (12н). Долгое нажатие на ответ — «Скопировать · Плохой ответ» (12м′).
 *
 * Суточные ответы закончились (Д1; SPEC-0-1, 2.4, D-191): поле закрыто, набранное остаётся, над
 * ним «Нить снова ответит завтра · Открыть сейчас»; быстрые вопросы работают. Экран доступа сам не
 * открывается. Первая подсказка «С чем носить…» открывает выбор вещи (Д4, Д5).
 *
 * Пока экран открыт и приложение на переднем плане, раз в 30 с по сокету уходит «я на экране Нити»
 * (1.6): готовый ответ тогда не шлёт пуш.
 */
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AppState,
  Clipboard,
  FlatList,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError, requestTransBorderConsent } from '../../api/client';
import { getShopProduct } from '../../api/shop';
import {
  likeStylistLook,
  mehStylistLook,
  onMeStylistLook,
  unlikeStylistLook,
  unmehStylistLook,
  uploadStylistPhoto,
} from '../../api/stylist';
import { ChatComposer } from '../../components/chat/ChatComposer';
import { ShopGoSheet, type ShopGoHandle } from '../../components/shop/ShopGoSheet';
import { AboutSheet } from '../../components/stylist/AboutSheet';
import { AttachSheet } from '../../components/stylist/AttachSheet';
import { PickItemSheet } from '../../components/stylist/PickItemSheet';
import { ReportSheet, type ReportSheetHandle } from '../../components/stylist/ReportSheet';
import {
  AnswerMenu,
  ChipRow,
  DaySeparator,
  Failed,
  Intro,
  LimitBar,
  LookTile,
  NitAvatar,
  NitBubble,
  PathCards,
  ReasonChips,
  ShopLine,
  Thinking,
  UserBubble,
} from '../../components/stylist/StylistParts';
import { ConfirmSheet } from '../../components/ui/ConfirmSheet';
import { Img } from '../../components/ui/Img';
import { Skeleton } from '../../components/ui/Skeleton';
import { haptics } from '../../lib/haptics';
import { pickChatPhotos } from '../../lib/pickChatPhoto';
import { useAndroidKeyboardHeight } from '../../lib/useAndroidKeyboardHeight';
import {
  FAILURE_TEXT,
  GIVE_UP_MS,
  LONG_WAIT_MS,
  MEH_REASONS,
  PATH_CHIPS,
  REFINE_CHIPS,
  ROUTE_CHIPS,
  bubbles,
  chipLabel,
  dayLabel,
  limitTitle,
  pendingAnswer,
  questionOf,
  timeLabel,
} from '../../lib/stylist';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { useAccess } from '../../store/access';
import { useConnectivity } from '../../store/connectivity';
import {
  catchUpStylist,
  clearStylistConversation,
  loadOlderStylist,
  loadStylist,
  markStylistSeen,
  outgoingMessage,
  replaceStylistMessage,
  retryStylist,
  sendStylist,
  setStylistSendErrorHandler,
  useStylist,
} from '../../store/stylist';
import { openLimit, openPaywall } from '../../lib/paywall';
import { useToast } from '../../store/toast';
import { sendWs } from '../../ws/socket';
import { color, font } from '../../theme';
import type { StylistChip, StylistContext, StylistLook, StylistMehReason, StylistMessage } from '../../types/stylist';
import type { PhotoFile } from '../../types/photo';

type Nav = NativeStackNavigationProp<RootStackParamList>;
const VIEW_EVERY_MS = 30_000;

type Row =
  | { key: string; kind: 'intro' }
  | { key: string; kind: 'day'; label: string }
  | { key: string; kind: 'user'; msg: StylistMessage; queued: boolean }
  | { key: string; kind: 'nit'; msg: StylistMessage }
  | { key: string; kind: 'mehAsk' };

export function StylistScreen() {
  const insets = useSafeAreaInsets();
  // Android edge-to-edge: окно под клавиатуру не ужимается, KeyboardAvoidingView там не работает —
  // без поправки клавиатура ложилась на поле ввода (владелец 29.10). На iOS всегда 0.
  const kbHeight = useAndroidKeyboardHeight();
  const nav = useNavigation<Nav>();
  const route = useRoute<RouteProp<RootStackParamList, 'Stylist'>>();
  const entry = route.params?.entry ?? 'style';
  const showToast = useToast((s) => s.show);

  const messages = useStylist((s) => s.messages);
  const loaded = useStylist((s) => s.loaded);
  const loadFailed = useStylist((s) => s.loadFailed);
  const outbox = useStylist((s) => s.outbox);
  const hasMore = useStylist((s) => s.hasMore);
  const startChips = useStylist((s) => s.chips);
  const contextChips = useStylist((s) => s.contextChips);
  const consent = useStylist((s) => s.consent);
  const available = useStylist((s) => s.available);
  const steps = useStylist((s) => s.steps);
  const quota = useStylist((s) => s.quota);
  const wardrobeEmpty = useStylist((s) => s.wardrobeEmpty);
  const plan = useAccess((s) => s.features?.plan ?? 'free');
  const accessOn = useAccess((s) => s.features?.access_on ?? false);
  const offline = useConnectivity((s) => s.offline);

  const [text, setText] = useState('');
  // Готовый вопрос входа (`ask`) уходит вместе с вещью сам: полоса контекста тогда не нужна.
  const [context, setContext] = useState<StylistContext | null>(
    route.params?.ask ? null : (route.params?.context ?? null),
  );
  const [photo, setPhoto] = useState<{ uri: string; id: string } | null>(null);
  // Кадр последнего вопроса с фото — для чипа «Добавить вещь в Шкаф» под ответом.
  const pickedFile = useRef<PhotoFile | null>(null);
  const sentFile = useRef<PhotoFile | null>(null);
  const [uploading, setUploading] = useState(false);
  const [menuFor, setMenuFor] = useState<number | null>(null);
  const [mehFor, setMehFor] = useState<{ answerId: number; n: number } | null>(null);
  const [now, setNow] = useState(() => Date.now());

  const reportRef = useRef<ReportSheetHandle>(null);
  const aboutRef = useRef<BottomSheetModal>(null);
  const clearRef = useRef<BottomSheetModal>(null);
  const attachRef = useRef<BottomSheetModal>(null);
  const pickRef = useRef<BottomSheetModal>(null);
  // Сервер отказал по потолку, которого в `quota` нет (Pro на техническом). Помним сутки отказа
  // (`period_end`): со сменой суток отказ перестаёт действовать сам.
  const [ceilingDay, setCeilingDay] = useState<string | null>(null);
  const goRef = useRef<ShopGoHandle>(null);
  const [clearing, setClearing] = useState(false);

  useEffect(() => {
    track('client:stylist_open', { entry });
    void loadStylist();
  }, [entry]);

  useEffect(() => {
    setStylistSendErrorHandler((e) => {
      if (e.code !== 'stylist_limit') {
        showToast(e.message);
        return;
      }
      // D-191 вместо части D-189: экран доступа сам не открывается. Вопрос возвращается в поле,
      // состояние лимита рисуется над ним по свежему остатку.
      const back = e.text;
      if (back) setText((cur) => cur || back);
      setCeilingDay(useStylist.getState().quota?.period_end ?? '');
      void catchUpStylist();
    });
    return () => setStylistSendErrorHandler(null);
  }, [showToast]);

  const limited = quota?.left === 0 || (ceilingDay != null && ceilingDay === (quota?.period_end ?? ''));
  useEffect(() => {
    if (limited) track('client:limit_shown', { part: 'stylist', trigger: 'stylist', platform: Platform.OS });
  }, [limited]);

  // Вход с «Сегодня»: готовый вопрос уходит сразу, кнопка на кадре открывает выбор вещи.
  const entryDone = useRef(false);
  useEffect(() => {
    if (entryDone.current || !(loaded || loadFailed)) return;
    entryDone.current = true;
    const ask = route.params?.ask;
    if (route.params?.pick) {
      pickRef.current?.present();
      return;
    }
    if (!ask) return;
    track('client:stylist_send', { kind: 'chip' });
    // Вопрос про вещь (карточка товара, новая вещь Шкафа) уходит с ней.
    const ctx = route.params?.context ?? null;
    sendStylist({ chipId: ask.chip.id, chipLabel: ask.chip.label, context: ctx });
  }, [loaded, loadFailed, route.params]);

  // Экран Нити на переднем плане: признак для сервера, догрузка, точка на розе гаснет.
  useFocusEffect(
    useCallback(() => {
      void catchUpStylist();
      markStylistSeen();
      const ping = () => {
        if (AppState.currentState === 'active') sendWs('{"type":"stylist_view"}');
      };
      ping();
      const timer = setInterval(ping, VIEW_EVERY_MS);
      const sub = AppState.addEventListener('change', (s) => {
        if (s === 'active') {
          ping();
          void catchUpStylist();
        } else sendWs('{"type":"stylist_leave"}');
      });
      return () => {
        clearInterval(timer);
        sub.remove();
        sendWs('{"type":"stylist_leave"}');
      };
    }, []),
  );

  // Связь вернулась — очередь уходит, ответы догружаются.
  useEffect(() => {
    if (!offline) void catchUpStylist();
  }, [offline]);

  useEffect(() => {
    markStylistSeen();
  }, [messages]);

  const pending = pendingAnswer(messages);
  // Часы ожидания: «Дольше обычного» на 20-й секунде, сдаёмся на 60-й.
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(() => setNow(Date.now()), 2000);
    return () => clearInterval(t);
  }, [pending]);
  const waited = pending ? now - new Date(pending.created_at).getTime() : 0;

  const lastDone = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const m = messages[i]!;
      if (m.author === 'nit') return m.status === 'done' ? m : null;
    }
    return null;
  }, [messages]);

  const rows = useMemo<Row[]>(() => {
    const out: Row[] = [];
    if (!hasMore) out.push({ key: 'intro', kind: 'intro' });
    let day = '';
    const push = (msg: StylistMessage, queued: boolean) => {
      const d = dayLabel(msg.created_at);
      if (d && d !== day && (messages.length > 0 || queued)) {
        // Первый день без разделителя, если переписка только началась сегодня.
        if (day !== '' || d !== 'Сегодня') out.push({ key: `day-${msg.id}`, kind: 'day', label: d });
        day = d;
      }
      out.push(
        msg.author === 'user'
          ? { key: `m-${msg.id}`, kind: 'user', msg, queued }
          : { key: `m-${msg.id}`, kind: 'nit', msg },
      );
      if (mehFor && msg.id === mehFor.answerId) out.push({ key: 'meh-ask', kind: 'mehAsk' });
    };
    for (const m of messages) push(m, false);
    for (const o of outbox) push(outgoingMessage(o), o.state === 'queued' && offline);
    return out.reverse();
  }, [messages, outbox, hasMore, mehFor, offline]);

  // ── действия ───────────────────────────────────────────────────────────────────────────────

  // Сообщение — свежее из стора, а не то, что было при тапе: иначе ответ сервера на первый тап
  // затирает оптимистичную правку второго (владелец 22.10: «нажал Не очень и всё сошло с ума»).
  const updateLook = useCallback((msg: StylistMessage, n: number, look: StylistLook) => {
    const cur = useStylist.getState().messages.find((m) => m.id === msg.id) ?? msg;
    replaceStylistMessage({
      ...cur,
      looks: cur.looks.map((l, i) => (i === n ? look : l)),
    });
  }, []);

  const onMeh = useCallback(
    (msg: StylistMessage, n: number) => {
      const look = msg.looks[n]!;
      haptics.tick();
      if (look.reaction === 'meh') {
        setMehFor(null);
        updateLook(msg, n, { ...look, reaction: null, reasons: [] });
        void unmehStylistLook(msg.id, n)
          .then((r) => updateLook(msg, n, r.look))
          .catch(() => updateLook(msg, n, look));
        return;
      }
      // Плитка гаснет сразу, реплика «Учту…» и причины — над полем (12б′).
      setMehFor({ answerId: msg.id, n });
      updateLook(msg, n, {
        ...look,
        reaction: 'meh',
        reasons: [],
        look_id: null,
      });
      void mehStylistLook(msg.id, n, [])
        .then((r) => updateLook(msg, n, r.look))
        .catch(() => updateLook(msg, n, look));
      track('client:stylist_look_reaction', { reaction: 'meh' });
    },
    [updateLook],
  );

  const onReason = useCallback(
    (key: string) => {
      if (!mehFor) return;
      const msg = useStylist.getState().messages.find((m) => m.id === mehFor.answerId);
      setMehFor(null);
      if (!msg) return;
      const reason = key as StylistMehReason;
      track('client:stylist_look_reaction', { reaction: 'meh', reason });
      void mehStylistLook(msg.id, mehFor.n, [reason])
        .then((r) => updateLook(msg, mehFor.n, r.look))
        .catch(() => showToast('Не получилось. Попробуй ещё раз.'));
    },
    [mehFor, updateLook, showToast],
  );

  const onLike = useCallback(
    (msg: StylistMessage, n: number) => {
      const look = msg.looks[n]!;
      haptics.commit();
      if (mehFor?.answerId === msg.id && mehFor.n === n) setMehFor(null);
      if (look.reaction === 'like') {
        updateLook(msg, n, { ...look, reaction: null });
        void unlikeStylistLook(msg.id, n)
          .then((r) => updateLook(msg, n, r.look))
          .catch(() => updateLook(msg, n, look));
        return;
      }
      updateLook(msg, n, { ...look, reaction: 'like', reasons: [] });
      track('client:stylist_look_reaction', { reaction: 'like' });
      void likeStylistLook(msg.id, n)
        .then((r) => {
          updateLook(msg, n, r.look);
          showToast('Образ на полке в Шкафу');
        })
        .catch((e: unknown) => {
          updateLook(msg, n, look);
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
        });
    },
    [mehFor, updateLook, showToast],
  );

  // «На мне» (SPEC-2, шаг 12): плитка сразу «Примеряю», готовый кадр приходит событием сокета
  // `stylist:answer` и встаёт на место сам. Образов на фото нет — экран доступа; нет фигуры или
  // идёт другая примерка — слова сервера тостом.
  const onOnMe = useCallback(
    (msg: StylistMessage, n: number) => {
      const look = msg.looks[n]!;
      haptics.tick();
      track('client:stylist_look_on_me', { source: 'button' });
      updateLook(msg, n, { ...look, on_me: 'pending' });
      void onMeStylistLook(msg.id, n)
        .then((r) => updateLook(msg, n, r.look))
        .catch((e: unknown) => {
          updateLook(msg, n, look);
          if (e instanceof ApiClientError && e.code === 'stylist_on_me_limit') {
            void openLimit(nav, 'look').then((opened) => {
              if (!opened) showToast(e.message);
            });
            return;
          }
          showToast(e instanceof ApiClientError ? e.message : 'Не получилось примерить. Попробуй ещё раз.');
        });
    },
    [updateLook, showToast, nav],
  );

  const openShop = useCallback(
    (msg: StylistMessage) => {
      const line = msg.shop_line;
      if (!line) return;
      const member = msg.looks[line.look_n]?.members.find((m) => m.product_id === line.product_id);
      track('client:stylist_shop_open', {
        role: member?.role === 'complement' ? 'complement' : 'fill',
      });
      getShopProduct(line.product_id)
        .then((d) =>
          goRef.current?.open({
            card: {
              id: d.id,
              title: d.title,
              price: d.price,
              pictures: d.pictures,
              store: d.store,
            },
            detail: d,
            entry: 'stylist',
          }),
        )
        .catch(() => showToast('Вещи уже нет в магазине.'));
    },
    [showToast],
  );

  const send = useCallback(async () => {
    const body = text.trim();
    if ((!body && !photo) || pending || uploading || limited) return;
    Keyboard.dismiss();
    const kind = photo ? 'photo' : context ? 'context' : 'text';
    track('client:stylist_send', { kind });
    sendStylist({
      text: body || 'С чем носить?',
      context,
      photoId: photo?.id,
      photoUri: photo?.uri,
    });
    if (photo) sentFile.current = pickedFile.current;
    setText('');
    setPhoto(null);
    setContext(null);
  }, [text, photo, pending, uploading, context, limited]);

  const onChip = useCallback(
    (chip: StylistChip) => {
      haptics.tick();
      if (ROUTE_CHIPS.has(chip.id)) {
        if (chip.id === 'pick_item') {
          Keyboard.dismiss();
          pickRef.current?.present();
        } else if (chip.id === 'build_mood') nav.navigate('Mood');
        else if (chip.id === 'browse_shops') nav.navigate('Tabs', { screen: 'Shops' });
        else
          nav.navigate('Tabs', {
            screen: 'Wardrobe',
            // «Добавить вещь в Шкаф» под ответом на фото — с этим же кадром (сверка 25.10).
            params: {
              addSeq: Date.now(),
              ...(chip.id === 'add_photo_item' && sentFile.current ? { addPhoto: sentFile.current } : {}),
            },
          });
        return;
      }
      if (pending) return;
      // Уточнение — про прошлый ответ: полоса контекста остаётся для следующего вопроса.
      const ctx = REFINE_CHIPS.has(chip.id) ? null : context;
      track('client:stylist_send', { kind: ctx ? 'context' : 'chip' });
      sendStylist({ chipId: chip.id, chipLabel: chip.label, context: ctx });
      if (ctx) setContext(null);
    },
    [nav, pending, context],
  );

  const pickPhoto = useCallback(
    async (source: 'camera' | 'gallery') => {
      attachRef.current?.dismiss();
      pickRef.current?.dismiss();
      const res = await pickChatPhotos(source);
      const file = res.photos[0];
      if (!file) {
        if (res.skippedBig) showToast('Фото слишком большое. Нужно до 8 МБ.');
        return;
      }
      setUploading(true);
      try {
        const up = await uploadStylistPhoto(file);
        pickedFile.current = file;
        setPhoto({ uri: file.uri, id: up.photo_id });
      } catch (e) {
        showToast(e instanceof ApiClientError ? e.message : 'Фото не загрузилось. Попробуй ещё раз.');
      } finally {
        setUploading(false);
      }
    },
    [showToast],
  );

  const onRetry = useCallback(
    (msg: StylistMessage) => {
      if (msg.status === 'failed') {
        void retryStylist(msg.id);
        return;
      }
      // Сдались на 60-й секунде, а сервер ещё собирает: перечитаем и подождём (свип — 90 с).
      void catchUpStylist().then(() => {
        const cur = useStylist.getState().messages.find((m) => m.id === msg.id);
        if (cur?.status === 'failed') void retryStylist(msg.id);
        else if (cur?.status !== 'done') {
          setNow(new Date(msg.created_at).getTime() + LONG_WAIT_MS);
          showToast('Ответ ещё собирается. Пришлю сюда.');
        }
      });
    },
    [showToast],
  );

  // ── отрисовка строк ────────────────────────────────────────────────────────────────────────

  const renderNit = (msg: StylistMessage) => {
    if (msg.status === 'queued' || msg.status === 'answering') {
      if (waited > GIVE_UP_MS) return <Failed text={FAILURE_TEXT.timeout} onRetry={() => onRetry(msg)} />;
      return <Thinking step={steps[msg.id] ?? null} long={waited > LONG_WAIT_MS} />;
    }
    if (msg.status === 'failed') {
      if (msg.failure === 'consent') return <Failed text={FAILURE_TEXT.consent} />;
      return (
        <Failed
          text={FAILURE_TEXT[msg.failure ?? 'provider']}
          onRetry={msg.failure === 'unavailable' ? undefined : () => onRetry(msg)}
        />
      );
    }
    const parts = bubbles(msg.text);
    const q = questionOf(messages, msg);
    const menu = menuFor === msg.id;
    return (
      <View>
        {parts.map((p, i) => (
          <NitBubble
            key={i}
            text={p}
            time={i === parts.length - 1 ? timeLabel(msg.created_at) : null}
            selected={menu}
            onLongPress={() => {
              haptics.tick();
              setMenuFor(msg.id);
            }}
          />
        ))}
        {menu ? (
          <AnswerMenu
            onCopy={() => {
              Clipboard.setString(parts.join('\n\n'));
              setMenuFor(null);
              showToast('Скопировано');
            }}
            onReport={() => {
              setMenuFor(null);
              reportRef.current?.open(msg.id);
            }}
          />
        ) : null}
        {msg.reported ? <Text style={styles.reported}>Ты пожаловалась</Text> : null}
        {msg.chips.some((c) => PATH_CHIPS[c.id]) ? <PathCards chips={msg.chips} onPress={onChip} /> : null}
        {msg.looks.length ? (
          <FlatList
            horizontal
            data={msg.looks}
            keyExtractor={(l) => String(l.n)}
            showsHorizontalScrollIndicator={false}
            style={styles.looks}
            contentContainerStyle={styles.looksContent}
            renderItem={({ item, index }) => (
              <LookTile
                look={item}
                photoUrl={q?.photo_url ?? null}
                onOpen={() => nav.navigate('StylistLook', { answerId: msg.id, n: index })}
                onMeh={() => onMeh(msg, index)}
                onLike={() => onLike(msg, index)}
                onOnMe={() => onOnMe(msg, index)}
              />
            )}
          />
        ) : null}
        {msg.shop_line ? (
          <ShopLine line={msg.shop_line} look={msg.looks[msg.shop_line.look_n] ?? null} onPress={() => openShop(msg)} />
        ) : null}
      </View>
    );
  };

  const renderRow = ({ item }: { item: Row }) => {
    switch (item.kind) {
      case 'intro':
        // Приветствие только когда известно, что истории нет (владелец 05.11), а не пока она грузится.
        return loaded || loadFailed ? (
          <Intro
            empty={wardrobeEmpty}
            onPhoto={() => {
              Keyboard.dismiss();
              attachRef.current?.present();
            }}
          />
        ) : (
          <View style={styles.skeletonChat} accessibilityLabel="Загружаю переписку">
            <Skeleton width="72%" height={56} rounded={16} />
            <Skeleton width="48%" height={40} rounded={16} />
          </View>
        );
      case 'day':
        return <DaySeparator label={item.label} />;
      case 'user':
        return <UserBubble msg={item.msg} queued={item.queued} />;
      case 'mehAsk':
        return <NitBubble text="Учту. Что не так с этим образом?" time={null} />;
      default:
        return renderNit(item.msg);
    }
  };

  // ── быстрые вопросы над полем ──────────────────────────────────────────────────────────────

  const chipSet: { id: string; label: string }[] = useMemo(() => {
    if (context) {
      const surface = context.kind === 'look' ? 'today' : 'item';
      return contextChips[surface] ?? [];
    }
    // Пути 12д стоят карточками под самим ответом — в строку над полем не дублируются.
    const rowChips = lastDone?.chips.filter((c) => !PATH_CHIPS[c.id]) ?? [];
    if (lastDone && rowChips.length)
      return rowChips.map((c) => ({
        id: c.id,
        label: chipLabel(c, lastDone),
      }));
    return messages.length ? [] : startChips;
  }, [context, contextChips, lastDone, messages.length, startChips]);

  const openNow = useCallback(() => {
    track('client:limit_choice', { part: 'stylist', choice: 'open_now' });
    void openPaywall(nav, { trigger: 'stylist' });
  }, [nav]);

  const placeholder = context
    ? context.kind === 'look'
      ? 'Спросить про этот образ'
      : 'Спросить про эту вещь'
    : 'Спросить Нить';

  const strip =
    context || photo || uploading ? (
      <View style={styles.strip}>
        {photo ? <Img uri={photo.uri} style={styles.stripThumb} contentFit="cover" /> : null}
        <Text style={styles.stripText} numberOfLines={1}>
          {uploading ? 'Загружаю фото…' : photo ? 'Фото к вопросу' : (context?.label ?? '')}
        </Text>
        <Pressable
          onPress={() => {
            setPhoto(null);
            setContext(null);
          }}
          accessibilityRole="button"
          accessibilityLabel="Убрать"
          hitSlop={10}
          style={styles.stripX}
        >
          <Ionicons name="close" size={18} color={color.muted} />
        </Pressable>
      </View>
    ) : null;

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <Pressable
          onPress={() => nav.goBack()}
          accessibilityRole="button"
          accessibilityLabel="Назад"
          style={styles.back}
        >
          <Ionicons name="chevron-back" size={24} color={color.ink} />
        </Pressable>
        <Pressable
          onPress={() => aboutRef.current?.present()}
          accessibilityRole="button"
          accessibilityLabel="Нить: про стилиста"
          style={styles.who}
        >
          <NitAvatar size={40} />
          <Text style={styles.name}>Нить</Text>
        </Pressable>
      </View>

      <KeyboardAvoidingView
        style={[styles.flex, kbHeight > 0 && { paddingBottom: kbHeight }]}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <Pressable style={styles.flex} onPress={() => setMenuFor(null)} accessible={false}>
          <FlatList
            inverted
            showsVerticalScrollIndicator={false}
            data={rows}
            keyExtractor={(r) => r.key}
            renderItem={renderRow}
            contentContainerStyle={[styles.list, !messages.length && !outbox.length && styles.listEmpty]}
            onEndReached={() => void loadOlderStylist()}
            onEndReachedThreshold={0.4}
            keyboardShouldPersistTaps="handled"
            keyboardDismissMode="interactive"
          />
        </Pressable>

        {!consent ? (
          <View style={[styles.off, { paddingBottom: insets.bottom + 12 }]}>
            <Text style={styles.offText}>
              Нить работает через сервис за рубежом, а он выключен в «Данных и приватности».
            </Text>
            <Pressable
              onPress={() =>
                requestTransBorderConsent({
                  sub: 'Нить отвечает через сервис за рубежом: туда уходят вопрос, вещи Шкафа словами и мерки.',
                  onGranted: () => void loadStylist(),
                })
              }
              accessibilityRole="button"
              style={styles.offBtn}
            >
              <Text style={styles.offBtnText}>Включить</Text>
            </Pressable>
          </View>
        ) : (
          <ChatComposer
            value={text}
            onChangeText={setText}
            onSend={() => void send()}
            sendDisabled={(!text.trim() && !photo) || pending != null || uploading || !available || limited}
            locked={limited}
            autoFocus={route.params?.focus === true && !limited}
            placeholder={available ? placeholder : 'Нить сейчас недоступна'}
            maxLength={500}
            bottomInset={kbHeight > 0 ? 0 : insets.bottom}
            onAttach={
              limited
                ? undefined
                : () => {
                    Keyboard.dismiss();
                    attachRef.current?.present();
                  }
            }
            attachLabel="Фото вещи"
            top={
              <>
                {limited ? (
                  <LimitBar
                    title={limitTitle(quota?.period_end ?? null, now)}
                    // Pro продавать нечего; касса выключена или демо-логин — вести некуда.
                    onOpen={plan !== 'pro' && accessOn ? openNow : undefined}
                  />
                ) : null}
                {mehFor ? (
                  <ReasonChips reasons={MEH_REASONS} onPress={onReason} />
                ) : text.trim() && !limited ? null : (
                  <ChipRow chips={chipSet} onPress={onChip} disabled={pending != null || !available} />
                )}
                {strip}
              </>
            }
          />
        )}
      </KeyboardAvoidingView>

      <AttachSheet
        ref={attachRef}
        onCamera={() => void pickPhoto('camera')}
        onGallery={() => void pickPhoto('gallery')}
        onItem={(it) => {
          attachRef.current?.dismiss();
          setContext({
            kind: 'item',
            id: it.id,
            label: it.title ?? it.category_word ?? 'Вещь из Шкафа',
          });
        }}
      />
      <PickItemSheet
        ref={pickRef}
        onCamera={() => void pickPhoto('camera')}
        onGallery={() => void pickPhoto('gallery')}
        onPick={(ctx) => {
          pickRef.current?.dismiss();
          setPhoto(null);
          setContext(ctx);
        }}
      />
      <ReportSheet
        ref={reportRef}
        onReported={(id) => {
          const msg = useStylist.getState().messages.find((m) => m.id === id);
          if (msg) replaceStylistMessage({ ...msg, reported: true });
        }}
      />
      <AboutSheet
        ref={aboutRef}
        onHowItWorks={() => {
          aboutRef.current?.dismiss();
          nav.navigate('LegalDoc', { slug: 'recsys' });
        }}
        onClear={() => {
          aboutRef.current?.dismiss();
          clearRef.current?.present();
        }}
      />
      <ConfirmSheet
        ref={clearRef}
        title="Очистить переписку?"
        body="Нить забудет, о чём говорили, и перестанет учитывать сказанное в подборе."
        note="Образы, которые ты отметила сердцем, останутся на полке, вещи — в Шкафу."
        primaryLabel="Очистить"
        cancelLabel="Оставить"
        busy={clearing}
        onConfirm={() => {
          setClearing(true);
          clearStylistConversation()
            .then(() => {
              clearRef.current?.dismiss();
              showToast('Переписка очищена');
            })
            .catch(() => showToast('Не получилось. Попробуй ещё раз.'))
            .finally(() => setClearing(false));
        }}
      />
      <ShopGoSheet ref={goRef} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  flex: { flex: 1 },
  header: {
    height: 56,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingLeft: 4,
    paddingRight: 16,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  back: {
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
  },
  who: {
    flex: 1,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  name: {
    fontFamily: font.semibold,
    fontSize: 16,
    lineHeight: 20,
    color: color.ink,
  },
  list: { paddingHorizontal: 16, paddingTop: 4, paddingBottom: 12 },
  listEmpty: { flexGrow: 1, justifyContent: 'center' },
  skeletonChat: { gap: 10, paddingHorizontal: 16 },
  looks: { marginTop: 8, marginRight: -16 },
  looksContent: { gap: 10, paddingRight: 16 },
  reported: {
    marginTop: 4,
    marginLeft: 6,
    fontFamily: font.regular,
    fontSize: 12,
    lineHeight: 16,
    color: color.muted,
  },
  strip: {
    marginHorizontal: 16,
    marginBottom: 8,
    minHeight: 40,
    paddingLeft: 10,
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    borderRadius: 12,
    backgroundColor: color.surfaceSunk,
  },
  stripThumb: { width: 28, height: 28, borderRadius: 6 },
  stripText: {
    flex: 1,
    fontFamily: font.semibold,
    fontSize: 13,
    color: color.ink,
  },
  stripX: {
    width: 40,
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
  off: {
    paddingHorizontal: 16,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: color.line,
    gap: 10,
  },
  offText: {
    fontFamily: font.regular,
    fontSize: 14,
    lineHeight: 20,
    color: color.muted,
  },
  offBtn: {
    height: 48,
    borderRadius: 13,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
  },
  offBtnText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
});
