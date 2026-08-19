import { Ionicons } from '@expo/vector-icons';
import type { RouteProp } from '@react-navigation/native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import {
  createLook,
  deleteLook,
  getDrawerOrder,
  getLook,
  getWardrobe,
  getWardrobeCategories,
  removeLookItem,
  renameLook,
  setLookItem,
} from '../../api/wardrobe';
import type { AddWardrobeHandle } from '../../components/wardrobe/AddWardrobeSheet';
import { AddWardrobeSheet } from '../../components/wardrobe/AddWardrobeSheet';
import { LookStage } from '../../components/wardrobe/LookStage';
import type { LookTryOnHandle } from '../../components/wardrobe/LookTryOnSheet';
import { LookTryOnSheet } from '../../components/wardrobe/LookTryOnSheet';
import { SlotReel } from '../../components/wardrobe/SlotReel';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { track } from '../../lib/telemetry';
import {
  BUCKET_LABEL,
  bucketOf,
  derivedSlot,
  WARDROBE_PICKER_BUCKETS,
  WEARABLE_SLOTS,
} from '../../lib/wardrobe';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { useTryOnHint } from '../../store/tryonHint';
import { color, font, radius, shadow, space } from '../../theme';
import type {
  Look,
  LookItem,
  LookSlot,
  WardrobeCustomCategory,
  WardrobeItem,
} from '../../types/wardrobe';

/** D-96: рулетки композера = шкафы комода юзера (вместо хардкода Верх/Низ|Платье/Обувь +
 * аксессуар-чипов). Слот вещи выводится из group_key (`derivedSlot`), конфликт одиночных слотов
 * (два верха из разных шкафов; платье ⟂ верх/низ) решается НЕДЕСТРУКТИВНО: побеждает более свежий
 * выбор, проигравшая рулетка приглушается с подписью и возвращается в образ, как только победитель
 * снят. Шкафы без надеваемых вещей («Другое», полки-аксессуарницы) — мультиселект-чипы, как
 * раньше. Гейты PM+UX 2026-08-16: approve на этой ревизии (см. DECISIONS D-96). */

const SLOT_NOM: Record<string, string> = {
  TOP: 'Верх',
  BOTTOM: 'Низ',
  DRESS: 'Платье',
  OUTERWEAR: 'Верхний слой',
  FOOTWEAR: 'Обувь',
};

/** Шкаф вещи = полка ?? бакет — та же «видимая категория», что и в комоде (D-94). */
function drawerKeyOf(it: WardrobeItem): string {
  return it.custom_category_id != null ? `c${it.custom_category_id}` : bucketOf(it);
}

/** Шкафы, которые рендерятся чипами-мультиселектом (ни одной надеваемой вещи): «Другое» всегда
 * (его содержимое — SWIMWEAR/бельё/детское/нераспознанное → ACCESSORY) и полки без body-вещей. */
function chipDrawerKeys(wardrobe: WardrobeItem[], customs: WardrobeCustomCategory[]): Set<string> {
  const wearableShelves = new Set<number>();
  for (const it of wardrobe) {
    if (it.custom_category_id != null && WEARABLE_SLOTS.has(derivedSlot(it.group_key)))
      wearableShelves.add(it.custom_category_id);
  }
  const keys = new Set<string>(['OTHER']);
  for (const c of customs) if (!wearableShelves.has(c.id)) keys.add(`c${c.id}`);
  return keys;
}

interface DrawerSection {
  key: string; // 'TOPS' | ... | 'OTHER' | 'c<id>'
  label: string;
  items: WardrobeItem[];
}

/** Зеркало серверного `look_tryon._CHAIN_ORDER` — порядок шагов примерки «от тела наружу».
 * ДЕРЖАТЬ В СИНХРОНЕ с бэком: превью шагов в шторке примерки строится здесь, а исполняет их
 * воркер по своему списку; разъезд = юзеру показали не тот порядок (BA-гейт D-98).
 * D-98: DRESS ПОСЛЕ TOP — платье надевается поверх верха/низа. */
const CHAIN_ORDER: LookSlot[] = ['BOTTOM', 'TOP', 'DRESS', 'OUTERWEAR', 'FOOTWEAR'];

/** Зеркало серверного `wardrobe_tryon_chain_max_garments` (config.py) — сервер авторитетен
 * (422 look_tryon_too_many), клиент лишь предупреждает заранее, чтобы тап по «Примерить» не
 * упирался в отказ. */
const TRYON_CHAIN_MAX = 3;

export function LookComposerScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { lookId: routeLookId, prefillItemId } =
    useRoute<RouteProp<RootStackParamList, 'LookComposer'>>().params;
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);
  // §3.7: одноразовая подсказка про примерку. Показывается, когда пилюля «Примерить» ВПЕРВЫЕ
  // появилась на экране (состав стал пригодным), и гаснет от любого действия по ней.
  const hintSeen = useTryOnHint((h) => h.seen);
  const hintHydrated = useTryOnHint((h) => h.hydrated);
  const markHintSeen = useTryOnHint((h) => h.markSeen);

  const lookIdRef = useRef<number | null>(routeLookId ?? null);
  const createPromise = useRef<Promise<Look> | null>(null);

  // Выбор: одна вещь на рулеточный шкаф + порядок свежести (конфликт-резолв) + мультиселект
  // аксессуаров из чип-шкафов + carryover (вещи легаси-лука, не поместившиеся в single-select
  // рулетку). Carryover живёт в луке, пока не проиграет конфликт свежему выбору юзера — тогда
  // сейв честно убирает его из образа (вещь остаётся в гардеробе); молча он не исчезает никогда.
  const [picks, setPicks] = useState<Map<string, WardrobeItem> | null>(
    routeLookId == null ? new Map() : null,
  );
  const [pickOrder, setPickOrder] = useState<string[]>([]);
  const [accSel, setAccSel] = useState<WardrobeItem[]>([]);
  const [carryover, setCarryover] = useState<WardrobeItem[]>([]);
  // Слоты вещей ЗАГРУЖЕННОГО лука — авторитет для резолва и сейва (ревью D-96): group_key вещи
  // мог смениться после сохранения лука (перекладка в комоде) — если резолвить восстановленное
  // по derivedSlot, легальный серверный лук даёт мнимый конфликт, экран становится dirty при
  // открытии, а сейв удаляет нетронутую вещь. Серверный слот дрейфа не имеет.
  const [restoredSlots, setRestoredSlots] = useState<Map<number, LookSlot>>(new Map());

  // Server truth for diffing on save (id → slot) + last saved title. State (не ref) — dirty-флаг
  // читает его в рендере.
  const [serverState, setServerState] = useState<{ slots: Map<number, LookSlot>; title: string }>({
    slots: new Map(),
    title: '',
  });
  const [wardrobe, setWardrobe] = useState<WardrobeItem[] | null>(null);
  const [customs, setCustoms] = useState<WardrobeCustomCategory[]>([]);
  const [drawerOrder, setDrawerOrder] = useState<string[]>([]);
  // §4.1: персистентный результат прошлой примерки из LookRead — шторка откроется сразу с ним,
  // когда её сессионный кэш пуст (например, после рестарта приложения).
  const [serverTryOn, setServerTryOn] = useState<{
    url: string;
    failedSlot: LookSlot | null;
  } | null>(null);
  const [title, setTitle] = useState('');
  const [saving, setSaving] = useState(false);
  const [stampVisible, setStampVisible] = useState(false);
  const stampShown = useRef(false);
  const addRef = useRef<AddWardrobeHandle>(null);

  // Единая загрузка с ретраем: любой фейл → честный error-стейт с «Повторить» (critique P1) —
  // ни фальшивого «пустого гардероба», ни вечного скелетона.
  const [loadError, setLoadError] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    const pLook = routeLookId != null ? getLook(routeLookId) : Promise.resolve(null);
    void Promise.all([getWardrobe(), getWardrobeCategories(), getDrawerOrder(), pLook])
      .then(([page, cats, ord, l]) => {
        if (!alive) return;
        const w = page.items;
        setWardrobe(w);
        setCustoms(cats);
        setDrawerOrder(ord.order);
        if (l != null) {
          setServerState({
            slots: new Map(l.items.map((li) => [li.item.id, li.slot])),
            title: l.title ?? '',
          });
          if (l.tryon_result_url != null)
            setServerTryOn({ url: l.tryon_result_url, failedSlot: l.tryon_failed_slot });
          // Восстановление выбора по шкафам: чип-шкаф → мультиселект; рулетка → первая вещь шкафа
          // становится позицией, остальные — carryover (легаси-луки со стопкой аксессуаров).
          const chipKeys = chipDrawerKeys(w, cats);
          const p = new Map<string, WardrobeItem>();
          const order: string[] = [];
          const acc: WardrobeItem[] = [];
          const co: WardrobeItem[] = [];
          for (const li of l.items) {
            const key = drawerKeyOf(li.item);
            if (chipKeys.has(key)) acc.push(li.item);
            else if (!p.has(key)) {
              p.set(key, li.item);
              order.push(key);
            } else co.push(li.item);
          }
          setPicks(p);
          setPickOrder(order);
          setAccSel(acc);
          setCarryover(co);
          setRestoredSlots(new Map(l.items.map((li) => [li.item.id, li.slot])));
          setTitle(l.title ?? '');
          if (l.items.some((li) => ['DRESS', 'TOP', 'BOTTOM'].includes(li.slot)))
            stampShown.current = true;
        } else if (prefillItemId != null) {
          // §3.7: пришли из шторки вещи — кладём её в свой шкаф, чтобы конструктор открылся не
          // пустым. Только в драфте: у существующего лука состав авторитетен с сервера.
          //
          // Драфт при этом НЕ создаётся: лук рождается лениво, при первом размещении (Ателье-
          // редизайн). Префилл — это готовый выбор, а не сохранённый лук, поэтому «трупы» из
          // просто открытого и брошенного конструктора не появляются.
          const seed = w.find((it) => it.id === prefillItemId);
          if (seed != null) {
            const key = drawerKeyOf(seed);
            if (chipDrawerKeys(w, cats).has(key)) setAccSel([seed]);
            else {
              setPicks(new Map([[key, seed]]));
              setPickOrder([key]);
            }
          }
          // seed == null — вещь удалили между открытием шторки и загрузкой: молча пустой драфт,
          // это ровно то, что было бы без префилла. Ошибку здесь показывать не за что.
        }
      })
      .catch(() => {
        if (alive) setLoadError(true);
      });
    return () => {
      alive = false;
    };
  }, [routeLookId, prefillItemId, loadAttempt]);

  // D-96: секции экрана из шкафов. Порядок — UX-гейт п.3: 4 базовых рулетки фиксированно
  // анатомически (они же — каркас образа, пустые видимы с «+ Добавить»), полки с надеваемыми
  // вещами хвостом в юзерском порядке комода (пустые скрыты), чип-шкафы в самом низу.
  const sections = useMemo<{ reels: DrawerSection[]; chips: DrawerSection[] } | null>(() => {
    if (wardrobe == null) return null;
    const chipKeys = chipDrawerKeys(wardrobe, customs);
    const byKey = new Map<string, WardrobeItem[]>();
    for (const it of wardrobe) {
      const k = drawerKeyOf(it);
      const arr = byKey.get(k);
      if (arr) arr.push(it);
      else byKey.set(k, [it]);
    }
    const reels: DrawerSection[] = WARDROBE_PICKER_BUCKETS.map((b) => ({
      key: b,
      label: BUCKET_LABEL[b],
      items: byKey.get(b) ?? [],
    }));
    const chips: DrawerSection[] = [];
    const rank = new Map(drawerOrder.map((k, i) => [k, i] as const));
    const shelves = customs
      .map((c) => ({ key: `c${c.id}`, label: c.name, items: byKey.get(`c${c.id}`) ?? [] }))
      .filter((s) => s.items.length > 0)
      .sort(
        (a, b) =>
          (rank.get(a.key) ?? Number.MAX_SAFE_INTEGER) -
          (rank.get(b.key) ?? Number.MAX_SAFE_INTEGER),
      );
    for (const s of shelves) (chipKeys.has(s.key) ? chips : reels).push(s);
    const other = byKey.get('OTHER') ?? [];
    if (other.length > 0) chips.push({ key: 'OTHER', label: BUCKET_LABEL.OTHER, items: other });
    return { reels, chips };
  }, [wardrobe, customs, drawerOrder]);

  // Слот вещи в композиции: серверный (для вещей загруженного лука — без дрейфа group_key),
  // иначе производный из group_key.
  const slotOf = useCallback(
    (it: WardrobeItem): LookSlot => {
      const stored = restoredSlots.get(it.id);
      const derived = derivedSlot(it.group_key);
      // D-98: старый композер схлопывал верхнюю одежду в слот «Верх» (отдельного слоя у него не
      // было — `one('TOP') ?? one('OUTERWEAR')`). Теперь верх и верхняя одежда уживаются, поэтому
      // легаси-пальто чиним на месте: иначе оно навсегда занимает слот свитера, а в цепочке
      // примерки едет шагом «верх» — то есть ПОД платьем вместо «поверх всего».
      if (stored === 'TOP' && derived === 'OUTERWEAR') return 'OUTERWEAR';
      return stored ?? derived;
    },
    [restoredSlots],
  );

  // Конфликт-резолв недеструктивно: идём от самого свежего выбора к самому старому; одиночный
  // слот занимает первый претендент, платье ⟂ верх/низ; проигравший ПИК остаётся в своей рулетке
  // как «suppressed» (приглушение + подпись) и вернётся сам, когда победитель снят. Carryover
  // (легаси-вещи, не поместившиеся в single-select рулетку) участвует САМЫМИ СТАРЫМИ записями
  // (ревью D-96: иначе он обходил резолв — сейв ловил серверный 422 или молчаливый eviction);
  // проигравший carryover просто выпадает из состава (сейв честно удалит его из лука — это
  // материализация видимого образа, вещь остаётся в гардеробе). ACCESSORY/BAG — открытый слой.
  const resolved = useMemo(() => {
    const winners = new Map<number, { slot: LookSlot; item: WardrobeItem }>();
    const suppressed = new Map<string, LookSlot>(); // drawerKey → слот-победитель, закрывший вход
    if (picks == null) return { winners, suppressed };
    const entries: { key: string | null; item: WardrobeItem }[] = [
      ...carryover.map((item) => ({ key: null, item })),
      ...pickOrder.flatMap((key) => {
        const item = picks.get(key);
        return item != null ? [{ key, item }] : [];
      }),
    ];
    const claimed = new Set<LookSlot>();
    for (let i = entries.length - 1; i >= 0; i--) {
      const e = entries[i];
      if (e == null) continue;
      const slot = slotOf(e.item);
      if (slot === 'ACCESSORY' || slot === 'BAG') {
        winners.set(e.item.id, { slot, item: e.item });
        continue;
      }
      // D-98 (owner 2026-08-16): платье больше НЕ исключает верх/низ — слоистые образы легальны
      // (платье поверх водолазки, поверх юбки/джинсов, с пальто). Остался единственный конфликт:
      // две вещи на один одиночный слот (два верха из разных шкафов).
      const blockedBy: LookSlot | null = claimed.has(slot) ? slot : null;
      if (blockedBy != null) {
        if (e.key != null) suppressed.set(e.key, blockedBy);
        continue;
      }
      claimed.add(slot);
      winners.set(e.item.id, { slot, item: e.item });
    }
    return { winners, suppressed };
  }, [picks, pickOrder, carryover, slotOf]);

  // Итоговый состав образа: победители резолва + аксессуары-чипы. Чип-выбор всегда едет открытым
  // слотом (ACCESSORY; легаси-BAG не перекладываем) — даже если у вещи в луке дрейфом остался
  // надеваемый слот: чип-шкаф = аксессуарный слой, надеваемое мимо резолва не протаскиваем.
  const desired = useMemo(() => {
    const m = new Map<number, { slot: LookSlot; item: WardrobeItem }>(resolved.winners);
    for (const it of accSel) {
      if (m.has(it.id)) continue;
      const r = restoredSlots.get(it.id);
      m.set(it.id, { slot: r === 'BAG' ? 'BAG' : 'ACCESSORY', item: it });
    }
    return m;
  }, [resolved, accSel, restoredSlots]);

  // Toast конфликта — один раз в момент ВОЗНИКНОВЕНИЯ, с дебаунсом после устаканивания рулетки
  // (PM/UX-гейт: не спамить на каждый tick скролла при TICK_THROTTLE_MS=60).
  const toastedSuppressed = useRef<Map<string, LookSlot>>(new Map());
  useEffect(() => {
    const t = setTimeout(() => {
      const fresh = [...resolved.suppressed.entries()].filter(
        ([k, by]) => toastedSuppressed.current.get(k) !== by,
      );
      toastedSuppressed.current = new Map(resolved.suppressed);
      const first = fresh[0];
      if (first == null || picks == null) return;
      const by = first[1];
      // D-98: конфликт остался ровно один — две вещи на одиночный слот (например, два верха из
      // разных шкафов). Поэтому и текст один: называем слот и говорим, что осталось.
      showToast(`${SLOT_NOM[by] ?? by} может быть только один — оставили последний выбор`);
    }, 350);
    return () => clearTimeout(t);
  }, [resolved, picks, slotOf, showToast]);

  // Stage renders the LIVE local composition — spins with the reels.
  const stageItems: LookItem[] = useMemo(
    () => [...desired.values()].map(({ slot, item }) => ({ slot, item })),
    [desired],
  );

  const outfitOn = useMemo(() => {
    const s = new Set([...desired.values()].map((d) => d.slot));
    return s.has('DRESS') || (s.has('TOP') && s.has('BOTTOM'));
  }, [desired]);
  useEffect(() => {
    if (outfitOn && !stampShown.current) {
      stampShown.current = true;
      setStampVisible(true);
      haptics.arrive();
    }
  }, [outfitOn]);

  // Сравнение слотов СТРОГОЕ: вещи загруженного лука несут свой серверный слот через slotOf
  // (легаси OUTERWEAR-как-TOP и BAG не «переезжают» и не делают экран dirty), а мягкие
  // эквивалентности в diff'е давали серверный eviction мимо клиента (ревью D-96: set нового TOP
  // молча выбивал легаси-вещь, пропущенную по эквивалентности).
  const dirty = useMemo(() => {
    if (picks == null) return false;
    if (desired.size !== serverState.slots.size) return true;
    for (const [id, { slot }] of desired) {
      if (serverState.slots.get(id) !== slot) return true;
    }
    return title.trim() !== serverState.title;
  }, [picks, desired, title, serverState]);

  const ensureLookId = useCallback(async (): Promise<number> => {
    if (lookIdRef.current != null) return lookIdRef.current;
    if (createPromise.current == null) createPromise.current = createLook(title.trim() || null);
    try {
      const l = await createPromise.current;
      lookIdRef.current = l.id;
      setServerState((p) => ({ ...p, title: l.title ?? '' }));
      return l.id;
    } catch (e) {
      createPromise.current = null;
      throw e;
    }
  }, [title]);

  /** The explicit save: diff local composition vs server, removes first (frees DRESS⟂TOP/BOTTOM),
   * then sets, then the title. Partial failure keeps the reconciled server state so retry only
   * re-applies the rest. `stay` — тихий сейв без ухода с экрана (путь «Примерить»: бэк строит
   * план по СЕРВЕРНОМУ луку, поэтому перед примеркой несохранённое обязано доехать). Suppressed-
   * выборы НЕ уезжают на сервер — только победители, 422 look_dress_conflict недостижим. */
  const save = useCallback(
    async (opts?: { stay?: boolean }): Promise<boolean> => {
      if (picks == null || saving) return false;
      setSaving(true);
      // Локальные копии на время батча: каждый ответ сервера реконсилирует их, а в state они
      // уезжают одним куском в конце (и при частичном фейле — чтобы retry доприменял остаток).
      let slots = new Map(serverState.slots);
      let sTitle = serverState.title;
      try {
        const id = await ensureLookId();
        // removes: на сервере есть, в композиции нет
        for (const itemId of [...slots.keys()]) {
          if (!desired.has(itemId)) {
            const updated = await removeLookItem(id, itemId);
            slots = new Map(updated.items.map((li) => [li.item.id, li.slot]));
          }
        }
        // sets: новое или сменившее слот (строго — слоты загруженного лука не дрейфуют, slotOf)
        for (const [itemId, { slot }] of desired) {
          if (slots.get(itemId) !== slot) {
            const updated = await setLookItem(id, itemId, slot);
            slots = new Map(updated.items.map((li) => [li.item.id, li.slot]));
          }
        }
        const t = title.trim();
        if (t !== sTitle) {
          await renameLook(id, t || null);
          sTitle = t;
        }
        setServerState({ slots, title: sTitle });
        // Carryover-вещь, удалённую этим сейвом (проиграла конфликт), больше не держим локально —
        // иначе снятие победителя «воскресит» её в составе (верификация D-96).
        setCarryover((prev) => prev.filter((it) => slots.has(it.id)));
        haptics.commit();
        showToast('Образ сохранён');
        if (!opts?.stay) {
          allowLeave.current = true; // сейв разрешает выход мимо beforeRemove-гарда
          nav.goBack();
        }
        return true;
      } catch (e) {
        setServerState({ slots, title: sTitle }); // частичный прогресс — не терять
        haptics.oops();
        showToast(
          e instanceof ApiClientError ? e.message : 'Не получилось сохранить. Попробуй ещё раз.',
        );
        return false;
      } finally {
        setSaving(false);
      }
    },
    [picks, saving, desired, title, serverState, ensureLookId, showToast, nav],
  );

  // Зеркала для listener'ов/колбэков (мутация — строго ДО хуков, которые их читают:
  // react-hooks/immutability). dirty читают beforeRemove-гард и openTryOn.
  const dirtyRef = useRef(false);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  // §4.1: надеваемые слоты итогового состава в порядке цепочки (от тела наружу). Это и превью
  // шагов в шторке примерки, и условие показа пилюли «Примерить» (план непуст).
  const previewSlots = useMemo<LookSlot[]>(() => {
    const present = new Set([...desired.values()].map((d) => d.slot));
    const s = CHAIN_ORDER.filter((c) => present.has(c));
    if (s.length === 1 && s[0] === 'FOOTWEAR') return []; // обувь без одежды — нечего надевать
    return s;
  }, [desired]);

  // §3.7: подсказка гейтится ФАКТОМ появления пилюли, а не входом на экран — рассказывать про
  // кнопку, которой ещё нет, бессмысленно. `hydrated` защищает от моргания у того, кто подсказку
  // уже видел: флаг читается из хранилища асинхронно.
  const showTryOnHint = hintHydrated && !hintSeen && previewSlots.length > 0;

  const tryOnRef = useRef<LookTryOnHandle>(null);
  const openTryOn = useCallback(async () => {
    track('client:tap', { target: 'look_tryon_open' });
    if (dirtyRef.current || lookIdRef.current == null) {
      // Тихий сейв перед примеркой — бэк строит план по серверному луку, не по локальным рулеткам.
      const ok = await save({ stay: true });
      if (!ok) return; // сейв уже показал тост с ошибкой
    }
    const id = lookIdRef.current;
    if (id != null) tryOnRef.current?.open(id, previewSlots, serverTryOn);
  }, [save, previewSlots, serverTryOn]);

  // Гард выхода живёт в beforeRemove (critique P1): ловит И хедер-кнопку, И iOS edge-свайп, И
  // Android hardware back — раньше жест молча уносил несохранённый образ мимо Alert'а.
  const serverRef = useRef(serverState);
  useEffect(() => {
    serverRef.current = serverState;
  }, [serverState]);
  const allowLeave = useRef(false);

  const cleanupCorpse = useCallback(() => {
    // Сохранённый лук, опустевший и безымянный — удаляем на любом пути выхода.
    const id = lookIdRef.current;
    if (id != null && serverRef.current.slots.size === 0 && serverRef.current.title === '') {
      void deleteLook(id).catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    return nav.addListener('beforeRemove', (e) => {
      if (allowLeave.current) return; // сейв/удаление уже разрешили выход
      if (tryOnRef.current?.isBusy()) {
        // Уход размонтирует шторку примерки — результат цепочки придёт в никуда, а бесплатная
        // попытка при полном успехе всё равно спишется. Предупреждаем честно.
        e.preventDefault();
        const busyAction = e.data.action;
        Alert.alert(
          'Примерка ещё идёт',
          'Если уйти, результат пропадёт — а попытка может потратиться.',
          [
            { text: 'Остаться', style: 'cancel' },
            {
              text: 'Уйти',
              style: 'destructive',
              onPress: () => {
                cleanupCorpse();
                allowLeave.current = true;
                nav.dispatch(busyAction);
              },
            },
          ],
        );
        return;
      }
      if (!dirtyRef.current) {
        cleanupCorpse();
        return; // чисто — выпускаем
      }
      e.preventDefault();
      const action = e.data.action;
      Alert.alert('Сохранить образ?', 'Есть несохранённые изменения.', [
        {
          text: 'Не сохранять',
          style: 'destructive',
          onPress: () => {
            cleanupCorpse();
            allowLeave.current = true;
            nav.dispatch(action);
          },
        },
        { text: 'Сохранить', onPress: () => void save() },
        { text: 'Отмена', style: 'cancel' },
      ]);
    });
  }, [nav, save, cleanupCorpse]);

  const confirmDelete = useCallback(() => {
    if (lookIdRef.current == null) {
      // Явный отказ от драфта — без вопросов про сохранение. Мутация ref'а в отложенном колбэке:
      // прямую в теле useCallback запрещает react-compiler (react-hooks/refs).
      requestAnimationFrame(() => {
        allowLeave.current = true;
        nav.goBack();
      });
      return;
    }
    const id = lookIdRef.current;
    Alert.alert('Удалить образ?', 'Вещи в гардеробе останутся.', [
      { text: 'Отмена', style: 'cancel' },
      {
        text: 'Удалить',
        style: 'destructive',
        onPress: () => {
          deleteLook(id)
            .then(() => {
              allowLeave.current = true;
              nav.goBack();
            })
            .catch(() => showToast('Не получилось удалить.'));
        },
      },
    ]);
  }, [nav, showToast]);

  const onAddedFromSheet = useCallback((wi: WardrobeItem) => {
    setWardrobe((prev) => [wi, ...(prev ?? []).filter((i) => i.id !== wi.id)]);
  }, []);
  // Батч из композера: заглушек здесь нет (рулеткам нечего показать до создания вещи) — вещи
  // просто докладываются в пул по мере готовности, тем же обработчиком, что одиночное добавление.
  const onBatchStartNoop = useCallback(() => undefined, []);
  const onBatchProgressFromSheet = useCallback((_key: string, wi: WardrobeItem) => {
    setWardrobe((prev) => [wi, ...(prev ?? []).filter((i) => i.id !== wi.id)]);
  }, []);
  const onBatchFailNoop = useCallback(() => undefined, []);
  const openAdd = useCallback(() => addRef.current?.open(), []);

  // Рулетка «позиция = выбор»: обновляем пик шкафа + двигаем его в конец порядка свежести
  // (резолв конфликтов идёт от свежего к старому).
  const onReelSelect = useCallback((key: string, item: WardrobeItem | null) => {
    setPicks((prev) => {
      if (prev == null) return prev;
      const next = new Map(prev);
      if (item == null) next.delete(key);
      else next.set(key, item);
      return next;
    });
    setPickOrder((prev) => {
      const rest = prev.filter((k) => k !== key);
      return item == null ? rest : [...rest, key];
    });
  }, []);

  // Аксессуарный слой в текущем составе — для клиентского капа (зеркало серверного
  // wardrobe_max_accessories_per_look = 6; сервер авторитетен, 422 look_accessories_full —
  // страховка). Без капа тут сейв упирался бы в 422 посреди батча (ревью D-96).
  const MAX_ACCESSORIES = 6;
  const accessoryCount = useMemo(
    () =>
      [...desired.values()].filter((d) => d.slot === 'ACCESSORY' || d.slot === 'BAG').length,
    [desired],
  );
  const toggleAccessory = useCallback(
    (it: WardrobeItem) => {
      const on = accSel.some((a) => a.id === it.id);
      if (!on && accessoryCount >= MAX_ACCESSORIES) {
        haptics.oops();
        showToast(`В образе максимум ${MAX_ACCESSORIES} аксессуаров`);
        return;
      }
      haptics.tick();
      setAccSel((prev) =>
        prev.some((a) => a.id === it.id) ? prev.filter((a) => a.id !== it.id) : [...prev, it],
      );
    },
    [accSel, accessoryCount, showToast],
  );

  const noGarments = wardrobe != null && wardrobe.length === 0;
  const loading = picks == null || sections == null;

  return (
    <Screen
      title="Образ"
      onBack={() => nav.goBack()} // beforeRemove-гард перехватит, если есть несохранённое
      headerRight={
        <Pressable
          onPress={confirmDelete}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel="Удалить образ"
        >
          <Ionicons name="ellipsis-horizontal" size={22} color={color.ink} />
        </Pressable>
      }
    >
      {loadError ? (
        <View style={styles.errorWrap}>
          <Text style={styles.errorTitle}>Не получилось открыть образ</Text>
          <Text style={styles.errorBody}>Проверь связь и попробуй ещё раз.</Text>
          <View style={styles.errorAction}>
            <Button
              label="Повторить"
              onPress={() => {
                setLoadError(false); // сброс тут, не в эффекте (react-hooks/set-state-in-effect)
                setLoadAttempt((a) => a + 1);
              }}
            />
          </View>
        </View>
      ) : loading ? (
        <View style={styles.loading}>
          {/* 312 = LookStage.frameFull.minHeight (D-98) — иначе сцена подпрыгнет после загрузки */}
          <Skeleton height={312} rounded={radius.block} />
          <Skeleton height={128} rounded={radius.md} />
          <Skeleton height={128} rounded={radius.md} />
        </View>
      ) : (
        <>
          <ScrollView
            contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 120 }]}
            showsVerticalScrollIndicator={false}
            keyboardShouldPersistTaps="handled"
          >
            <View style={styles.stageWrap}>
              <LookStage items={stageItems} stampVisible={stampVisible} />
            </View>

            <TextInput
              style={styles.titleInput}
              value={title}
              onChangeText={setTitle}
              placeholder="Назови образ"
              placeholderTextColor={color.muted}
              maxLength={120}
              returnKeyType="done"
              accessibilityLabel="Название образа"
            />

            {noGarments ? (
              <View style={styles.emptyWrap}>
                <Text style={styles.emptyText}>
                  В гардеробе пока пусто. Добавь вещи — и собери из них образ.
                </Text>
              </View>
            ) : (
              <>
                {sections.reels.map((sec) => {
                  const by = resolved.suppressed.get(sec.key) ?? null;
                  return (
                    <View key={sec.key}>
                      {/* Приглушение — на обёртке рулетки, подпись-причина СНАРУЖИ (полная
                          читаемость — ревью D-96); рулетка остаётся живой (opacity не глушит
                          жесты). key по голове списка: prepend новой вещи ремаунтит рулетку —
                          SlotReel держит scroll-offset и позиционируется по selectedId только
                          на маунте, без ремаунта центр разъезжался с выбором (ревью D-96). */}
                      <View style={by != null ? styles.reelOff : null}>
                        <SlotReel
                          key={`h${sec.items[0]?.id ?? 'e'}`}
                          label={sec.label}
                          items={sec.items}
                          selectedId={picks.get(sec.key)?.id ?? null}
                          emptyAction={{ label: '+ Добавить', onPress: openAdd }}
                          onSelect={(it) => onReelSelect(sec.key, it)}
                        />
                      </View>
                      {by != null ? (
                        <Text style={styles.reelOffHint}>
                          Не войдёт — {(SLOT_NOM[by] ?? by).toLowerCase()} уже в образе
                        </Text>
                      ) : null}
                    </View>
                  );
                })}

                {sections.chips.map((sec) => {
                  const selCount = sec.items.filter((i) =>
                    accSel.some((a) => a.id === i.id),
                  ).length;
                  return (
                    <View key={sec.key} style={styles.accBlock}>
                      <Text style={styles.accLabel}>
                        {sec.label}
                        {selCount ? ` · ${selCount}` : ''}
                      </Text>
                      <ScrollView
                        horizontal
                        showsHorizontalScrollIndicator={false}
                        contentContainerStyle={styles.accRow}
                      >
                        {sec.items.map((it, i) => {
                          const on = accSel.some((a) => a.id === it.id);
                          return (
                            <Pressable
                              key={it.id}
                              onPress={() => toggleAccessory(it)}
                              style={[
                                styles.accChip,
                                on ? styles.accChipOn : null,
                                { transform: [{ rotate: `${on ? -2 : i % 2 ? 1 : -1}deg` }] },
                              ]}
                              accessibilityRole="button"
                              accessibilityState={{ selected: on }}
                              accessibilityLabel={it.title ?? 'Аксессуар'}
                            >
                              <Img
                                uri={it.photo}
                                style={styles.accImg}
                                contentFit={it.has_cutout ? 'contain' : 'cover'}
                                recyclingKey={`acc-${it.id}`}
                              />
                            </Pressable>
                          );
                        })}
                      </ScrollView>
                    </View>
                  );
                })}
              </>
            )}
          </ScrollView>

          {/* Явное сохранение (owner): графит-пилюля; активна только при несохранённых изменениях.
              Рядом — «Примерить» (§4.1): светлая вторичная, видна когда в композиции есть что надеть. */}
          <View
            style={[styles.saveWrap, { paddingBottom: Math.max(insets.bottom, space.md) }]}
            pointerEvents="box-none"
          >
            {previewSlots.length > TRYON_CHAIN_MAX ? (
              // D-98: слоистые образы легко перебирают кап цепочки — предупреждаем ДО тапа,
              // чтобы «Примерить» не упиралось в серверный отказ (кап не трогаем: PM оставил 3,
              // авто-обрезка молча списала бы лук за состав, который юзер не выбирал — BA).
              <View style={styles.capHint}>
                <Text style={styles.capHintText}>
                  Примерка берёт до {TRYON_CHAIN_MAX} вещей — сними лишнее
                </Text>
              </View>
            ) : showTryOnHint ? (
              // §3.7: знакомство с флагманом. Стоит в том же слоте, что и предупреждение о капе,
              // и уступает ему: сломанный состав важнее знакомства. Тап по подсказке гасит её —
              // выход есть и помимо самой кнопки, но взаимодействие она не блокирует
              // (`saveWrap` — pointerEvents="box-none", подсказка не накрывает рулетки).
              <Pressable
                onPress={markHintSeen}
                style={[styles.capHint, styles.tryHint]}
                accessibilityRole="button"
                accessibilityLabel="Понятно"
              >
                <Text style={styles.tryHintText}>Здесь можно примерить образ на себе</Text>
              </Pressable>
            ) : null}
            <View style={styles.pillRow} pointerEvents="box-none">
              {previewSlots.length > 0 ? (
                <Pressable
                  onPress={() => {
                    markHintSeen(); // подсказка сделала работу — второй раз не нужна
                    void openTryOn();
                  }}
                  disabled={saving}
                  style={({ pressed }) => [
                    styles.tryPill,
                    pressed ? styles.tryPillPressed : null,
                    saving ? styles.savePillDisabled : null,
                  ]}
                  accessibilityRole="button"
                  accessibilityLabel="Примерить образ на себе"
                >
                  <Ionicons name="sparkles" size={15} color={color.accentDeep} />
                  <Text style={styles.tryPillText}>Примерить</Text>
                </Pressable>
              ) : null}
              <Pressable
                onPress={() => void save()}
                disabled={!dirty || saving}
                style={({ pressed }) => [
                  styles.savePill,
                  pressed && dirty ? styles.savePillPressed : null,
                  !dirty || saving ? styles.savePillDisabled : null,
                ]}
                accessibilityRole="button"
                accessibilityLabel="Сохранить образ"
              >
                <Text style={styles.savePillText}>{saving ? 'Сохраняю…' : 'Сохранить образ'}</Text>
              </Pressable>
            </View>
          </View>
        </>
      )}

      <AddWardrobeSheet
        ref={addRef}
        onAdded={onAddedFromSheet}
        onBatchStart={onBatchStartNoop}
        onBatchProgress={onBatchProgressFromSheet}
        onBatchFail={onBatchFailNoop}
        onBatchEnd={onBatchStartNoop}
      />
      <LookTryOnSheet ref={tryOnRef} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  loading: { paddingHorizontal: space.gutter, paddingTop: 8, gap: 14 },
  errorWrap: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: space.xl,
    gap: 10,
  },
  errorTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink, textAlign: 'center' },
  errorBody: { fontFamily: font.regular, fontSize: 14, color: color.muted, textAlign: 'center' },
  errorAction: { alignSelf: 'stretch', marginTop: 12 },
  content: { paddingTop: 4, gap: 16 },
  stageWrap: { paddingHorizontal: space.gutter },
  titleInput: {
    marginHorizontal: space.gutter,
    backgroundColor: color.surface,
    borderRadius: radius.md,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 16,
    paddingVertical: 14,
    fontSize: 16,
    fontFamily: font.regular,
    color: color.ink,
  },
  // Проигравшая конфликт рулетка: приглушена, но ЖИВАЯ (докрутить/сменить выбор можно — UX-гейт).
  reelOff: { opacity: 0.45 },
  reelOffHint: {
    fontFamily: font.regular,
    fontSize: 12,
    color: color.muted,
    paddingHorizontal: space.gutter,
    marginTop: 6,
  },
  accBlock: { gap: 8 },
  accLabel: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.ink,
    paddingHorizontal: space.gutter,
  },
  accRow: { paddingHorizontal: space.gutter, gap: 10 },
  accChip: {
    width: 56,
    height: 56,
    borderRadius: radius.md,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
    borderWidth: 1.5,
    borderColor: 'transparent',
  },
  accChipOn: { borderColor: color.accentDeep },
  accImg: { width: '100%', height: '100%' },
  emptyWrap: { paddingHorizontal: space.gutter, paddingVertical: 24 },
  emptyText: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.muted,
    textAlign: 'center',
  },
  saveWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
  },
  pillRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  capHint: {
    alignSelf: 'center',
    marginBottom: 8,
    backgroundColor: color.surface,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: color.line,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  capHintText: { fontFamily: font.medium, fontSize: 12, color: color.muted },
  // Подсказка живёт в слоте capHint, но говорит другим тоном: предупреждение о капе — про
  // поломку (тихий muted), знакомство с фичей — приглашение, поэтому светлая роза и ink-текст.
  tryHint: { backgroundColor: color.accentTint, borderColor: color.accentTint },
  tryHintText: { fontFamily: font.semibold, fontSize: 12, color: color.accentDeep },
  tryPill: {
    minHeight: 52,
    paddingHorizontal: 20,
    borderRadius: radius.pill,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: color.line,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    ...shadow.card,
  },
  tryPillPressed: { backgroundColor: color.surfaceSunk },
  tryPillText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  savePill: {
    minHeight: 52,
    paddingHorizontal: 32,
    borderRadius: radius.pill,
    backgroundColor: color.btnBg,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.float,
  },
  savePillPressed: { backgroundColor: color.btnBgHover },
  savePillDisabled: { opacity: 0.4 },
  savePillText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
});
