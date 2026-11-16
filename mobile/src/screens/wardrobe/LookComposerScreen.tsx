import { Ionicons } from '@expo/vector-icons';
import type { RouteProp } from '@react-navigation/native';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import { ApiClientError } from '../../api/client';
import {
  createLook,
  deleteLook,
  getDrawerOrder,
  getLook,
  getWardrobe,
  getWardrobeCategories,
  removeLookItem,
  hideDailyLook,
  saveDailyLook,
  renameLook,
  setLookItem,
  setLookLayout,
  setLookMannequin,
} from '../../api/wardrobe';
import type { AddWardrobeHandle } from '../../components/wardrobe/AddWardrobeSheet';
import { AddWardrobeSheet } from '../../components/wardrobe/AddWardrobeSheet';
import { LookStage } from '../../components/wardrobe/LookStage';
import type { LookTryOnHandle } from '../../components/wardrobe/LookTryOnSheet';
import { LookTryOnSheet } from '../../components/wardrobe/LookTryOnSheet';
import { Segmented } from '../../components/wardrobe/Segmented';
import { SlotReel } from '../../components/wardrobe/SlotReel';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { PinchZoom } from '../../components/ui/PinchZoom';
import { Screen } from '../../components/ui/Screen';
import { Skeleton } from '../../components/ui/Skeleton';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { layoutPayload } from '../../lib/lookLayout';
import { track } from '../../lib/telemetry';
import {
  BUCKET_LABEL,
  derivedSlot,
  TRYON_CHAIN_MAX,
  TRYON_CHAIN_ORDER,
  WARDROBE_PICKER_BUCKETS,
} from '../../lib/wardrobe';
import { chipDrawerKeys, drawerKeyOf, groupLookItems } from '../../lib/wardrobeLooks';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog, showDialog } from '../../store/dialog';
import { openLimit, openPaywall } from '../../lib/paywall';
import { useAccess } from '../../store/access';
import { useToast } from '../../store/toast';
import { color, font, radius, shadow, space } from '../../theme';
import type {
  Look,
  LookItem,
  LookLayout,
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

interface DrawerSection {
  key: string; // 'TOPS' | ... | 'OTHER' | 'c<id>'
  label: string;
  items: WardrobeItem[];
}

/** Порядок цепочки примерки и её кап — зеркала бэка в `lib/wardrobe.ts` (TRYON_CHAIN_*). */
const CHAIN_ORDER = TRYON_CHAIN_ORDER;

/** Пауза перед записью раскладки, мс. Считается от последнего жеста. */
const LAYOUT_FLUSH_MS = 600;

/** Вещь на своём автоместе. База, к которой применяется точечная правка (вынос вперёд). */
const FLAT: LookLayout = { dx: 0, dy: 0, scale: 1, deg: 0, z: null };

/** Ожидание вырезок после «Примерить в гардеробе» с карточки образа (05.10). */
const PREP_POLL_MS = 3000;
const PREP_MAX_MS = 90_000;

export function LookComposerScreen() {
  const nav = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const { lookId: routeLookId, prefillItemId, autoTryOn } =
    useRoute<RouteProp<RootStackParamList, 'LookComposer'>>().params;
  const insets = useSafeAreaInsets();
  const showToast = useToast((s) => s.show);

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

  // ---- D-119: ручная раскладка сцены ----
  //
  // Жесты включены ВСЕГДА, отдельного режима нет (owner 2026-08-26 снял его вместе с панелью
  // кнопок). `layouts` — дельты по id вещи, они же источник правды для сцены. `stageView`
  // переключает сцену между раскладкой и оплаченным кадром примерки.
  const [layouts, setLayouts] = useState<Map<number, LookLayout>>(new Map());
  const [stageView, setStageView] = useState<'layout' | 'tryon'>('layout');
  // Силуэт формы — свойство ЭТОГО образа (owner 2026-08-26), а не настройка приложения. Первая
  // редакция сделала общий тумблер, и владелец забраковал: выключив силуэт у одного образа, он
  // получал его выключенным у всех. Значение приезжает с образом и уезжает на сервер.
  //
  // Локальное состояние ведёт себя оптимистично: тумблер обязан откликаться мгновенно, а запрос
  // может идти сколько угодно. У черновика образа на сервере ещё нет — значение доедет сразу
  // после сохранения, тем же путём, что и раскладка.
  // Открыт образ дня. У него обычное сохранение мертво по построению (состав совпадает с
  // серверным) и вело бы не туда: правка писалась бы в строку образа дня, а в лукбук всё равно
  // ничего бы не попало. Поэтому здесь другая кнопка и другой путь.
  const [isDaily, setIsDaily] = useState(false);
  const [mannequinOn, setMannequinOn] = useState(true);
  const mannequinRef = useRef(true);
  useEffect(() => {
    mannequinRef.current = mannequinOn;
  }, [mannequinOn]);
  /** D-121-зеркало: экран отпочковался от подбора на сегодня (`forkedFromDaily` ниже — он
   *  вычисляется позже, а читают его отсюда и из таймера раскладки). */
  const forkedRef = useRef(false);
  const toggleMannequin = useCallback(() => {
    haptics.tick();
    const next = !mannequinRef.current;
    setMannequinOn(next);
    const id = lookIdRef.current;
    // Отпочковались — `lookIdRef` ещё указывает на строку ПОДБОРА, и писать силуэт туда нельзя.
    // Сервер бы принял (силуэт подбору править разрешено), и в этом вся ловушка: человек собирает
    // свой образ, а меняется вид карточки подбора в ленте. Держим локально — `save` дошлёт новому
    // образу, ровно как у пустого черновика.
    if (id != null && !forkedRef.current)
      void setLookMannequin(id, next).catch(() => showToast('Не получилось сохранить'));
  }, [showToast]);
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
          if (l.tryon_result_url != null) {
            setServerTryOn({ url: l.tryon_result_url, failedSlot: l.tryon_failed_slot });
            // Оплаченный кадр открывается ПЕРВЫМ. До D-119 он доставался единственным путём — тапом
            // по пилюле «Примерить», то есть человек, уже заплативший, чтобы увидеть своё, должен
            // был нажать кнопку «сделать это ещё раз». Ровно те условия, что дали инцидент
            // 2026-08-01, только на уровень глубже (гейт UX, must-fix).
            setStageView('tryon');
          }
          setIsDaily(l.daily === true);
          setMannequinOn(l.mannequin ?? true);
          setLayouts(
            new Map(
              l.items.flatMap((li) => (li.layout != null ? [[li.item.id, li.layout] as const] : [])),
            ),
          );
          // Восстановление выбора по шкафам (`groupLookItems`): чип-шкаф → мультиселект; рулетка →
          // первая вещь шкафа становится позицией, остальные — carryover (легаси-луки со стопкой).
          const g = groupLookItems(
            l.items.map((li) => li.item),
            chipDrawerKeys(w, cats),
          );
          setPicks(g.picks);
          setPickOrder(g.order);
          setAccSel(g.acc);
          setCarryover(g.carryover);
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
  //
  // Вещь в составе — всегда СВЕЖИЙ объект из шкафа по id: `picks` держат снимок на момент выбора, а
  // у вещи, которую воркер ещё готовит (вырезка, пэкшот после «Примерить в гардеробе»), кадр
  // меняется под ногами. Иначе доска показывала сырой кадр магазина, пока рулетку не тронешь
  // (владелец 08.10). Слоты и выбор от этого не зависят: они по id.
  const freshById = useMemo(
    () => new Map((wardrobe ?? []).map((it) => [it.id, it] as const)),
    [wardrobe],
  );
  const desired = useMemo(() => {
    const m = new Map<number, { slot: LookSlot; item: WardrobeItem }>();
    for (const [id, w] of resolved.winners) m.set(id, { slot: w.slot, item: freshById.get(id) ?? w.item });
    for (const it of accSel) {
      if (m.has(it.id)) continue;
      const r = restoredSlots.get(it.id);
      m.set(it.id, { slot: r === 'BAG' ? 'BAG' : 'ACCESSORY', item: freshById.get(it.id) ?? it });
    }
    return m;
  }, [resolved, accSel, restoredSlots, freshById]);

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
    () =>
      [...desired.values()].map(({ slot, item }) => ({
        slot,
        item,
        layout: layouts.get(item.id) ?? null,
      })),
    [desired, layouts],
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

  /** D-121: открыт подбор на сегодня, и человек тронул его состав или название. С этой секунды
   *  экран собирает уже СВОЙ образ, а не правит подбор.
   *
   * ЗАЧЕМ. Сервер отвечает 400 `look_is_daily` на четыре ручки — переименование, удаление,
   * добавление вещи и снятие вещи (`look_service._editable_look`). А конструктор — единственный
   * экран, где подбор открывается с живыми рулетками: он образы не различал и предлагал поменять
   * верх у того, чей состав менять нельзя. «Открыла подбор, поменяла верх, жму Примерить»
   * упиралось в отказ, и правки терялись безвозвратно.
   *
   * Из двух честных выходов — запереть экран на просмотр или отпочковать копию — выбран второй.
   * Первый отнимает ровно то, зачем в подбор и заходят: примерить его чуть иначе. Второй не
   * отнимает ничего и ничего не стоит.
   *
   * ПОЧЕМУ ВЫЧИСЛЯЕТСЯ, А НЕ ВЗВОДИТСЯ ФЛАГОМ. Первая редакция отпочковывала копию событием, из
   * `onSelect` рулетки. Так нельзя: `SlotReel` зовёт `onSelect` на КАЖДОМ пройденном делении, ещё
   * в движении (`onDetent`), а не по остановке. То есть человек, просто листающий свой верх, чтобы
   * посмотреть, что там есть, уже на первом делении получал «это теперь новый образ» — и получал
   * навсегда, даже вернувшись ровно туда, откуда начал. Признак-вычисление самолечится: докрутил
   * назад — снова подбор, и ничего не случилось.
   *
   * СЕРВЕРНОЙ КОПИИ ЗДЕСЬ НЕТ. `POST /looks/{id}/save` был бы хуже втройне: занимает слот в лимите
   * образов, может отказать `looks_full` в ответ на кручение рулетки и тащит за собой ОПЛАЧЕННЫЙ
   * кадр примерки — тот самый, который после смены состава показывает уже другой образ. Свой образ
   * рождается там же, где у обычного черновика: при сохранении или перед примеркой (`save`).
   *
   * Строка подбора остаётся нетронутой при любом исходе — она же память ротации, и без неё слейт
   * на сегодня перестанет находиться, а следующее открытие гардероба закажет второй платный
   * рендер. */
  const forkedFromDaily = isDaily && dirty;

  /** Подбор, которого не касались: единственное состояние, где кнопка «Сохранить» кладёт к себе
   *  серверную КОПИЮ, а корзина скрывает, а не удаляет. */
  const dailyPristine = isDaily && !dirty;
  useEffect(() => {
    forkedRef.current = forkedFromDaily;
  }, [forkedFromDaily]);

  /** Оплаченный кадр примерки, который сейчас честно показывать. Состав тронули — кадр нарисован
   *  по ПРЕЖНЕМУ, и он про другой образ; вернули как было — кадр снова про этот. Сцена от этого
   *  на первом же делении рулетки переключается с кадра на раскладку, и это не побочный эффект, а
   *  то, чего экрану как раз не хватало: пока стоял замороженный кадр, крутить рулетки можно было
   *  вообще без всякого отклика. */
  const shownTryOn = forkedFromDaily ? null : serverTryOn;

  /** id образа, в который пишем. Нет — создаём (ленивое рождение черновика).
   *
   * `fresh` — «известный id не годится, нужен НОВЫЙ образ». Ровно один случай: отпочкование от
   * подбора на сегодня (D-121), где `lookIdRef` указывает на строку подбора, а писать в неё
   * нельзя. Промис создания общий, поэтому повторный вызов вернёт тот же новый образ, а не
   * заведёт второй. */
  const ensureLookId = useCallback(async (opts?: { fresh?: boolean }): Promise<number> => {
    if (!opts?.fresh && lookIdRef.current != null) return lookIdRef.current;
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

  // ---- D-119: сохранение раскладки ----
  //
  // Пишем ПОСЛЕ КАЖДОГО ЖЕСТА (owner), но через короткую паузу: подряд идущие сдвиг, щипок и
  // поворот — это одна правка в глазах человека и один запрос в сети. Пауза считается от
  // ПОСЛЕДНЕГО жеста, поэтому «каждый раз, как закончил» соблюдается, а очередь из запросов при
  // быстрой возне не выстраивается.
  const layoutsRef = useRef(layouts);
  useEffect(() => {
    layoutsRef.current = layouts;
  }, [layouts]);

  // Вещи, которые сейчас на сцене. Раскладка убранной вещи на сервер не едет: прод 01.10 — её
  // слишком большой сдвиг оставался в наборе и ронял 422 каждое следующее сохранение.
  const liveIdsRef = useRef<ReadonlySet<number>>(new Set());
  useEffect(() => {
    liveIdsRef.current = new Set(desired.keys());
  }, [desired]);

  const flushLayout = useCallback(() => {
    const id = lookIdRef.current;
    // Черновик: вещей на сервере ещё нет, писать раскладку некуда. Она доедет сразу после
    // сохранения образа — `save` дошлёт её сам. Отпочковавшийся подбор (D-121) — тот же черновик:
    // `lookIdRef` пока указывает на строку подбора, и раскладка уехала бы в карточку ленты, хотя
    // человек возит вещи в своём образе.
    if (id == null || forkedRef.current) return;
    void setLookLayout(id, layoutPayload(layoutsRef.current, liveIdsRef.current)).catch(() =>
      showToast('Раскладку не удалось сохранить'),
    );
  }, [showToast]);

  // Ref на актуальную функцию — нужен размонтированию: таймер там надо не просто погасить, а
  // дослать то, что он держал, иначе последний жест перед уходом с экрана пропадёт молча.
  const flushRef = useRef(flushLayout);
  useEffect(() => {
    flushRef.current = flushLayout;
  }, [flushLayout]);

  const flushTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const commitLayout = useCallback((id: number, l: LookLayout) => {
    setLayouts((prev) => new Map(prev).set(id, l));
    if (flushTimer.current != null) clearTimeout(flushTimer.current);
    flushTimer.current = setTimeout(() => {
      flushTimer.current = null;
      flushRef.current();
    }, LAYOUT_FLUSH_MS);
  }, []);

  /** Тап по вещи — вынести её над остальными. Счётчик, а не флаг: у вынесенных вещей выше та,
   *  которую тронули позже, поэтому «пальто поверх кофты» и «кофта поверх пальто» — два разных
   *  состояния, а не одно. Набор нормализуем при каждой правке (0..N по порядку): без этого
   *  счётчик у долгоживущего образа рос бы до серверного потолка. */
  const raiseItem = useCallback((id: number) => {
    setLayouts((prev) => {
      const ranked = [...prev.entries()]
        .filter(([, l]) => l.z != null)
        .sort((a, b) => (a[1].z ?? 0) - (b[1].z ?? 0))
        .map(([k]) => k)
        .filter((k) => k !== id);
      ranked.push(id);
      const next = new Map(prev);
      ranked.forEach((k, i) => {
        next.set(k, { ...(next.get(k) ?? FLAT), z: i });
      });
      return next;
    });
    if (flushTimer.current != null) clearTimeout(flushTimer.current);
    flushTimer.current = setTimeout(() => {
      flushTimer.current = null;
      flushRef.current();
    }, LAYOUT_FLUSH_MS);
  }, []);

  useEffect(
    () => () => {
      if (flushTimer.current == null) return;
      clearTimeout(flushTimer.current);
      flushRef.current();
    },
    [],
  );

  const allowLeave = useRef(false);

  /** Уйти с экрана мимо гарда «есть несохранённое».
   *
   * Отдельный колбэк, а не строчка по месту, и объявлен ВЫШЕ всех, кто уходит с экрана. Правило
   * `react-hooks/immutability` разрешает менять значение только тому хуку, который захватил его
   * первым; стоит `save` тронуть `allowLeave` раньше — и любая другая мутация становится
   * ошибкой линта. Один вход в мутацию решает это раз и навсегда. */
  const leaveScreen = useCallback(() => {
    allowLeave.current = true;
    nav.goBack();
  }, [nav]);

  /** The explicit save: diff local composition vs server, removes first (frees DRESS⟂TOP/BOTTOM),
   * then sets, then the title. Partial failure keeps the reconciled server state so retry only
   * re-applies the rest. `stay` — тихий сейв без ухода с экрана (путь «Примерить»: бэк строит
   * план по СЕРВЕРНОМУ луку, поэтому перед примеркой несохранённое обязано доехать). Suppressed-
   * выборы НЕ уезжают на сервер — только победители, 422 look_dress_conflict недостижим. */
  const save = useCallback(
    async (opts?: { stay?: boolean }): Promise<boolean> => {
      if (picks == null || saving) return false;
      setSaving(true);
      // D-121: отпочкование от подбора на сегодня коммитится ЗДЕСЬ — снимком на время батча, а не
      // заранее. Своего образа на сервере ещё нет, значит и снимать с него нечего: базой сравнения
      // становится пустота, а не состав подбора. Не сделать этого — и сейв первым делом честно
      // пойдёт снимать вещи подбора с только что созданного пустого образа и получит 404.
      const forking = forkedFromDaily;
      // Локальные копии на время батча: каждый ответ сервера реконсилирует их, а в state они
      // уезжают одним куском в конце (и при частичном фейле — чтобы retry доприменял остаток).
      let slots = forking ? new Map<number, LookSlot>() : new Map(serverState.slots);
      // Пустое имя базой, хотя `createLook` ниже заведёт образ сразу с набранным: лишний PATCH на
      // этом пути дешевле, чем предположение о том, с каким именем создался образ.
      let sTitle = forking ? '' : serverState.title;
      // Отпочкование состоялось? Нужно только `catch`: пока образ не создан, «частичного прогресса»
      // не существует, и записывать пустую базу в `serverState` нельзя — она бы стёрла состав
      // подбора, и докрутить рулетку обратно к нему стало бы уже невозможно.
      let created = !forking;
      try {
        const id = await ensureLookId(forking ? { fresh: true } : undefined);
        created = true;
        if (forking) {
          // Образ создан — только теперь экран перестаёт быть подбором. Раньше нельзя: упади
          // создание на `wardrobe_looks_full`, и человек остался бы без подбора на экране, но и
          // без своего образа, то есть без обеих кнопок сразу.
          setIsDaily(false);
          // Кадр подбора с собой НЕ едет: он нарисован по прежнему составу и принадлежит строке
          // подбора (её `tryon_result_key`). Оставить — показать на новом образе картинку чужого.
          setServerTryOn(null);
        }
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
        // D-119: у черновика вещей на сервере не было, и раскладка копилась только локально.
        // Теперь адресаты появились — дошлём её тем же сохранением, иначе она молча пропадёт.
        if (!mannequinRef.current)
          void setLookMannequin(id, false).catch(() => undefined);
        if (layoutsRef.current.size > 0)
          void setLookLayout(id, layoutPayload(layoutsRef.current, new Set(slots.keys()))).catch(
            () => undefined,
          );
        // Carryover-вещь, удалённую этим сейвом (проиграла конфликт), больше не держим локально —
        // иначе снятие победителя «воскресит» её в составе (верификация D-96).
        setCarryover((prev) => prev.filter((it) => slots.has(it.id)));
        haptics.commit();
        showToast('Образ сохранён');
        if (!opts?.stay) leaveScreen(); // сейв разрешает выход мимо beforeRemove-гарда
        return true;
      } catch (e) {
        if (created) setServerState({ slots, title: sTitle }); // частичный прогресс — не терять
        haptics.oops();
        showToast(
          e instanceof ApiClientError ? e.message : 'Не получилось сохранить. Попробуй ещё раз.',
        );
        return false;
      } finally {
        setSaving(false);
      }
    },
    [
      picks,
      saving,
      desired,
      title,
      serverState,
      ensureLookId,
      showToast,
      leaveScreen,
      forkedFromDaily,
    ],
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
    // Обувь в цепочку не входит, поэтому одинокая обувь даёт пустой план — нечего надевать.
    return CHAIN_ORDER.filter((c) => present.has(c));
  }, [desired]);

  const tryOnRef = useRef<LookTryOnHandle>(null);
  const openTryOn = useCallback(async () => {
    track('client:tap', { target: 'look_tryon_open' });
    // Примерять нечем — до выбора фото: у бесплатной шторка «когда будет снова» (SPEC-2, шаг 6),
    // у платной прежний экран доступа (D-189). Сервер проверит сам.
    const f = useAccess.getState().features;
    if (f && f.tryon_left + f.tryon_wallet + (f.look_wallet ?? 0) <= 0) {
      if (await openLimit(nav, 'tryon')) return;
    }
    if (dirtyRef.current || lookIdRef.current == null) {
      // Тихий сейв перед примеркой — бэк строит план по серверному луку, не по локальным рулеткам.
      //
      // D-121: вот то самое место, где подбор на сегодня и ломался. Тронутый состав делал экран
      // `dirty`, сейв шёл в те же четыре ручки, что сервер закрыл, и «Примерить» гарантированно
      // упиралось в 400 `look_is_daily` — тупик без выхода, потому что и правки было не сохранить.
      // Теперь `dirty` у подбора значит «отпочковались», и сейв создаёт СВОЙ образ. Нетронутый
      // подбор сюда не заходит вовсе: `dirty` false, а сама ручка `/tryon` подбору разрешена.
      const ok = await save({ stay: true });
      if (!ok) return; // сейв уже показал тост с ошибкой
    }
    const id = lookIdRef.current;
    if (id != null) tryOnRef.current?.open(id, previewSlots, shownTryOn);
  }, [save, previewSlots, shownTryOn, nav]);

  // «Примерить в гардеробе» с карточки образа в ленте Shop (05.10): образ уже сохранён сервером,
  // товары только что легли в шкаф, и у них ещё сырой кадр магазина — вырезку или пэкшот делает
  // воркер за секунды (владелец 05.10: «надо как-то обыгрывать ожидание»). Пока вещи готовятся,
  // сцена под вуалью со счётчиком, шкаф перечитывается раз в `PREP_POLL_MS`; готовы все — вуаль
  // уходит и примерка открывается сама. Не успели за `PREP_MAX_MS` — открываем на исходных
  // кадрах: примерка их принимает, а ждать дольше хуже. Один раз на заход.
  const [prepTimedOut, setPrepTimedOut] = useState(false);
  const lookItemIds = useMemo(() => [...serverState.slots.keys()], [serverState]);
  const prepPending = useMemo(
    () =>
      wardrobe == null
        ? lookItemIds.length
        : lookItemIds.filter((id) => wardrobe.find((w) => w.id === id)?.bg_status === 'PENDING')
            .length,
    [wardrobe, lookItemIds],
  );
  const prepReady = wardrobe != null && lookItemIds.length > 0 && prepPending === 0;
  const preparing = !!autoTryOn && !prepTimedOut && !prepReady;
  useEffect(() => {
    if (!autoTryOn) return;
    const t = setTimeout(() => setPrepTimedOut(true), PREP_MAX_MS);
    return () => clearTimeout(t);
  }, [autoTryOn]);
  useEffect(() => {
    if (!preparing || wardrobe == null) return;
    const t = setTimeout(() => {
      void getWardrobe()
        .then((page) => {
          setWardrobe(page.items);
          // Выбор по шкафам снимается заново с перечитанного шкафа (владелец 08.10: на доске
          // оставались сырые кадры, рулетка стояла на «без вещи»): у готовящейся вещи меняется кадр,
          // может смениться и шкаф. Только пока человек ничего не трогал: его выбор важнее.
          if (dirtyRef.current) return;
          const byId = new Map(page.items.map((it) => [it.id, it] as const));
          const items = lookItemIds.flatMap((id) => {
            const it = byId.get(id);
            return it != null ? [it] : [];
          });
          const g = groupLookItems(items, chipDrawerKeys(page.items, customs));
          setPicks(g.picks);
          setPickOrder(g.order);
          setAccSel(g.acc);
          setCarryover(g.carryover);
        })
        .catch(() => undefined);
    }, PREP_POLL_MS);
    return () => clearTimeout(t);
  }, [preparing, wardrobe, lookItemIds, customs]);
  const autoFired = useRef(false);
  useEffect(() => {
    if (!autoTryOn || autoFired.current || preparing) return;
    if (wardrobe == null || lookItemIds.length === 0) return;
    autoFired.current = true;
    void openTryOn();
  }, [autoTryOn, preparing, wardrobe, lookItemIds, openTryOn]);

  // Гард выхода живёт в beforeRemove (critique P1): ловит И хедер-кнопку, И iOS edge-свайп, И
  // Android hardware back — раньше жест молча уносил несохранённый образ мимо диалога.
  const serverRef = useRef(serverState);
  useEffect(() => {
    serverRef.current = serverState;
  }, [serverState]);

  const cleanupCorpse = useCallback(() => {
    // Сохранённый лук, опустевший и безымянный — удаляем на любом пути выхода.
    //
    // Кроме подбора на сегодня (D-121). Сервер его удалить и не даст (400 `look_is_daily`), но
    // дело не в отказе: строка подбора — память ротации, и стереть её значит и предложить человеку
    // заново то, от чего он отказался, и оплатить сборку нового слейта. Отпочковавшийся образ сюда
    // тоже не попадает — пока `isDaily`, своего на сервере ещё не создано.
    if (isDaily) return;
    const id = lookIdRef.current;
    if (id != null && serverRef.current.slots.size === 0 && serverRef.current.title === '') {
      void deleteLook(id).catch(() => undefined);
    }
  }, [isDaily]);


  useEffect(() => {
    return nav.addListener('beforeRemove', (e) => {
      if (allowLeave.current) return; // сейв/удаление уже разрешили выход
      if (tryOnRef.current?.isBusy()) {
        // Уход размонтирует шторку примерки — результат цепочки придёт в никуда, а бесплатная
        // попытка при полном успехе всё равно спишется. Предупреждаем честно.
        e.preventDefault();
        const busyAction = e.data.action;
        void confirmDialog({
          title: 'Примерка ещё идёт',
          body: 'Если уйти, результат пропадёт — а попытка может потратиться.',
          confirmLabel: 'Уйти',
          cancelLabel: 'Остаться',
        }).then((leave) => {
          if (!leave) return;
          cleanupCorpse();
          allowLeave.current = true;
          nav.dispatch(busyAction);
        });
        return;
      }
      if (!dirtyRef.current) {
        cleanupCorpse();
        return; // чисто — выпускаем
      }
      e.preventDefault();
      const action = e.data.action;
      // Порядок кнопок задаёт AppDialog (опасное → утвердительное), здесь только состав.
      // Третьей кнопки «Отмена» тут нет намеренно (owner 2026-08-21): она значила «остаться на
      // экране», а у шторки для этого уже есть свайп вниз и тап по фону — оба дают null, на
      // который ветка ниже не реагирует, то есть человек просто остаётся. Отдельная кнопка была
      // третьим способом сделать ровно то же самое. Уход уже отменён через e.preventDefault().
      void showDialog({
        title: 'Сохранить образ?',
        body: 'Есть несохранённые изменения.',
        actions: [
          { id: 'discard', label: 'Не сохранять', tone: 'danger' },
          { id: 'save', label: 'Сохранить' },
        ],
      }).then((choice) => {
        if (choice === 'discard') {
          cleanupCorpse();
          allowLeave.current = true;
          nav.dispatch(action);
        } else if (choice === 'save') {
          void save();
        }
      });
    });
  }, [nav, save, cleanupCorpse]);

  const confirmDelete = useCallback(() => {
    // D-121: отпочковавшийся подбор — такой же черновик, как пустой: своего образа на сервере ещё
    // нет, а строку подбора удалять нельзя и не нужно. Значит корзина здесь значит «выбросить то,
    // что я собрал», и делает ровно это — выходит, оставив подбор в ленте как был.
    if (lookIdRef.current == null || forkedFromDaily) {
      // Явный отказ от драфта — без вопросов про сохранение. Мутация ref'а в отложенном колбэке:
      // прямую в теле useCallback запрещает react-compiler (react-hooks/refs).
      requestAnimationFrame(() => {
        allowLeave.current = true;
        nav.goBack();
      });
      return;
    }
    const id = lookIdRef.current;
    // D-121: у образа дня это НЕ удаление, и корзина ведёт себя иначе. Строка образа дня — память
    // подбора: по ней он не повторяет составы две недели. Стереть её значит разрешить предложить
    // человеку ровно то, от чего он только что отказался. Дыра была открыта: кнопка не различала
    // образ дня и удаляла его жёстко (нашёл UX-гейт 2026-08-26).
    if (isDaily) {
      void confirmDialog({
        title: 'Скрыть образ?',
        body: 'Он пропадёт из ленты. Завтра будет новый.',
        confirmLabel: 'Скрыть',
      }).then((yes) => {
        if (!yes) return;
        hideDailyLook(id)
          .then(() => {
            allowLeave.current = true;
            nav.goBack();
          })
          .catch(() => showToast('Не получилось скрыть.'));
      });
      return;
    }
    void confirmDialog({
      title: 'Удалить образ?',
      body: 'Вещи в гардеробе останутся.',
      confirmLabel: 'Удалить',
    }).then((yes) => {
      if (!yes) return;
      deleteLook(id)
        .then(() => {
          allowLeave.current = true;
          nav.goBack();
        })
        .catch(() => showToast('Не получилось удалить.'));
    });
  }, [nav, showToast, isDaily, forkedFromDaily]);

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

  /** D-119: положить НЕТРОНУТЫЙ подбор на сегодня к себе — серверной КОПИЕЙ.
   *
   * Одна дорога, и это правка D-121. Раньше здесь была развилка «состав тронут / не тронут», и
   * тронутая ветка отпочковывала образ прямо тут: обнуляла `lookIdRef`, чистила `serverState` и
   * звала `save()`. Ветка не работала. `save` в этот момент держит в замыкании ЕЩЁ СТАРЫЙ
   * `serverState` — обнуление приезжает только следующим рендером, — поэтому первым делом честно
   * шёл снимать вещи подбора со свежесозданного пустого образа, получал 404 и обрывал сохранение
   * на полпути. Теперь отпочкование коммитится внутри самого `save`, локальным снимком, а сюда с
   * `dailyPristine` доходит только нетронутый подбор — копировать всегда есть что.
   *
   * Копия серверная, потому что здесь она даёт то, чего локальная дать не может: раскладку и
   * ОПЛАЧЕННЫЙ кадр примерки под новым ключом. Состав не менялся — значит кадр по-прежнему про
   * этот образ, и терять его было бы расточительством.
   *
   * Строка подбора остаётся нетронутой: слейт на сегодня обязан продолжать находиться, иначе
   * следующее открытие гардероба закажет второй платный рендер. Повторный тап безопасен —
   * `copy_look` идемпотентен по `src_look_id` и вернёт ту же копию, а не вторую.
   */
  const saveDaily = useCallback(async () => {
    if (saving) return;
    const id = lookIdRef.current;
    if (id == null) return;
    setSaving(true);
    try {
      await saveDailyLook(id);
      haptics.commit();
      showToast('Образ сохранён');
      leaveScreen();
    } catch (e) {
      haptics.oops();
      showToast(e instanceof ApiClientError ? e.message : 'Не получилось сохранить.');
    } finally {
      setSaving(false);
    }
  }, [saving, showToast, leaveScreen]);

  return (
    <Screen
      title="Образ"
      onBack={() => nav.goBack()} // beforeRemove-гард перехватит, если есть несохранённое
      headerRight={
        // D-114: было «•••» — иконка обещала выбор, а вела прямо в подтверждение удаления.
        // Действие здесь ровно одно, поэтому честнее не заводить меню из одного пункта, а
        // назвать кнопку тем, что она делает.
        // D-121: у нетронутого подбора это действие НЕ удаление, а «убрать из ленты» — и знак
        // обязан говорить то же, что делает кнопка. Корзина над подбором обещала стереть его
        // насовсем, хотя строка подбора нажатие переживает намеренно (она же память ротации).
        // Тронул состав — перед человеком снова черновик, и корзина снова корзина.
        <Pressable
          onPress={confirmDelete}
          hitSlop={10}
          accessibilityRole="button"
          accessibilityLabel={dailyPristine ? 'Скрыть образ' : 'Удалить образ'}
        >
          <Ionicons
            name={dailyPristine ? 'eye-off-outline' : 'trash-outline'}
            size={21}
            color={color.ink}
          />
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
              {/* Переключатель есть только когда есть что переключать. Открыт на «Примерке»:
                  оплаченный кадр человек должен увидеть, а не найти. */}
              {shownTryOn != null ? (
                <View style={styles.stageSwitch}>
                  <Segmented
                    options={[
                      { value: 'layout', label: 'Раскладка' },
                      { value: 'tryon', label: 'Примерка' },
                    ]}
                    value={stageView}
                    onChange={(v) => {
                      haptics.tick();
                      setStageView(v);
                    }}
                  />
                </View>
              ) : null}

              {shownTryOn != null && stageView === 'tryon' ? (
                <Pressable
                  onPress={() => void openTryOn()}
                  accessibilityRole="button"
                  accessibilityLabel="Примерка этого образа, открыть крупно"
                >
                  {/* Щипок разглядывает кадр на месте, тап открывает его во весь экран. Зум тем же
                      `PinchZoom`, что в шторке примерки: один и тот же результат не должен требовать
                      разных жестов в зависимости от того, откуда на него смотрят. */}
                  <PinchZoom style={styles.tryonZoom}>
                    <Img uri={shownTryOn.url} style={styles.tryonFrame} contentFit="cover" />
                  </PinchZoom>
                  {shownTryOn.failedSlot != null ? (
                    <Text style={styles.tryonPartial}>
                      Кадр частичный — {(SLOT_NOM[shownTryOn.failedSlot] ?? '').toLowerCase()}{' '}
                      надеть не вышло
                    </Text>
                  ) : null}
                </Pressable>
              ) : (
                <View>
                  <LookStage
                    items={stageItems}
                    stampVisible={stampVisible}
                    editable
                    mannequin={mannequinOn}
                    onLayoutChange={commitLayout}
                    onRaise={raiseItem}
                  />
                  {preparing ? (
                    <View
                      style={styles.prepVeil}
                      accessible
                      accessibilityRole="progressbar"
                      accessibilityLabel={`Готовим вещи к примерке, готово ${lookItemIds.length - prepPending} из ${lookItemIds.length}`}
                    >
                      <ActivityIndicator color={color.primaryDeep} />
                      <Text style={styles.prepTitle}>Готовим вещи к примерке</Text>
                      {lookItemIds.length > 0 ? (
                        <Text style={styles.prepSub}>
                          {`Готово ${lookItemIds.length - prepPending} из ${lookItemIds.length}`}
                        </Text>
                      ) : null}
                    </View>
                  ) : null}
                  {/* Тумблер силуэта — в углу самой сцены, а не отдельной строкой под ней: он
                      управляет тем, что нарисовано ВНУТРИ кадра, и снаружи читался бы как настройка
                      экрана. Иконкой без подписи: подпись «Манекен» рядом с манекеном ничего не
                      добавляет, а место занимает. */}
                  <Pressable
                    onPress={toggleMannequin}
                    style={({ pressed }) => [
                      styles.mannequinToggle,
                      pressed ? styles.mannequinTogglePressed : null,
                    ]}
                    accessibilityRole="switch"
                    accessibilityState={{ checked: mannequinOn }}
                    accessibilityLabel="Показывать силуэт фигуры"
                  >
                    <Ionicons
                      name={mannequinOn ? 'body' : 'body-outline'}
                      size={17}
                      color={mannequinOn ? color.primaryDeep : color.muted}
                    />
                  </Pressable>
                </View>
              )}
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

            {/* D-121: единственное место, где развилка объяснена ДО того, как в неё попали, и
                единственное, где видно, что случилось после. Тостом это делать нельзя: он говорит
                один раз, а состояние тут переключается туда-обратно вместе с рулеткой.

                Почему без кнопок и без тревоги: ничего плохого не происходит. Подбор в ленте
                остаётся как был при любом исходе, а собранное человек либо сохранит, либо нет. */}
            {isDaily ? (
              <Text style={styles.dailyNote}>
                {forkedFromDaily
                  ? 'Это уже новый образ — подбор на сегодня останется в ленте как был.'
                  : 'Это подбор на сегодня. Поменяешь что-нибудь — получится новый образ, а подбор останется.'}
              </Text>
            ) : null}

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
              // D-98: слоистые образы перебирают кап цепочки — предупреждаем ДО тапа, чтобы
              // «Примерить» не упиралось в серверный отказ. С волны 0 SWAP 2.0 кап 3 и обувь вне
              // цепочки: верх+низ+верхняя проходят, платье поверх верха и низа с верхней — уже
              // четыре. Молча резать хвост на ЭТОМ пути нельзя: состав собрал человек, и списание
              // ушло бы за не тот образ, что он выбрал (BA).
              <View style={styles.capHint}>
                <Text style={styles.capHintText}>
                  Примерка берёт до {TRYON_CHAIN_MAX} вещей, обувь не считается. Сними лишнее
                </Text>
              </View>
            ) : null}
            <View style={styles.pillRow} pointerEvents="box-none">
              {previewSlots.length > 0 ? (
                <Pressable
                  onPress={() => void openTryOn()}
                  disabled={saving || preparing}
                  style={({ pressed }) => [
                    styles.tryPill,
                    pressed ? styles.tryPillPressed : null,
                    saving || preparing ? styles.savePillDisabled : null,
                  ]}
                  accessibilityRole="button"
                  accessibilityLabel={preparing ? 'Готовим вещи к примерке' : 'Примерить образ на себе'}
                >
                  <Ionicons name="body-outline" size={15} color={color.accentDeep} />
                  <Text style={styles.tryPillText}>{preparing ? 'Готовим вещи…' : 'Примерить'}</Text>
                </Pressable>
              ) : null}
              {/* У НЕТРОНУТОГО подбора кнопка ДРУГАЯ и всегда живая. Обычное сохранение там
                  мертво по построению: оно активируется отличием состава от серверного, а у
                  подбора он совпадает. И даже нажатое, оно писало бы в саму строку подбора,
                  откуда в лукбук ничего не попадает, — а сервер теперь и вовсе отвечает на такую
                  запись 400 `look_is_daily`. Отсюда и текст: человек кладёт образ К СЕБЕ, а не
                  сохраняет правку.

                  Тронул состав — `dailyPristine` гаснет, и кнопка становится обычной: сохранять
                  тут уже своё, и путь у него общий со всеми черновиками (D-121). */}
              <Pressable
                onPress={() => void (dailyPristine ? saveDaily() : save())}
                disabled={saving || (!dailyPristine && !dirty)}
                style={({ pressed }) => [
                  styles.savePill,
                  pressed && (dailyPristine || dirty) ? styles.savePillPressed : null,
                  saving || (!dailyPristine && !dirty) ? styles.savePillDisabled : null,
                ]}
                accessibilityRole="button"
                accessibilityLabel={dailyPristine ? 'Сохранить в мои образы' : 'Сохранить образ'}
              >
                {/* «Сохранить», а не «Сохранить в мои образы»: рядом стоит «Примерить», и длинная
                    надпись выдавливала пилюли за края экрана. Полную формулировку человек уже
                    видел кнопкой в просмотре образа, здесь она только повторяется. Для
                    скринридера метка осталась полной — там места сколько угодно. */}
                <Text style={styles.savePillText}>
                  {saving ? 'Сохраняю…' : dailyPristine ? 'Сохранить' : 'Сохранить образ'}
                </Text>
              </Pressable>
            </View>
          </View>
        </>
      )}

      <AddWardrobeSheet
        ref={addRef}
        onLimit={() => void openPaywall(nav, { trigger: 'wardrobe' })}
        onAdded={onAddedFromSheet}
        onBatchStart={onBatchStartNoop}
        onBatchProgress={onBatchProgressFromSheet}
        onBatchFail={onBatchFailNoop}
        onBatchEnd={onBatchStartNoop}
      />
      <LookTryOnSheet ref={tryOnRef} onNoCredits={() => openLimit(nav, 'tryon')} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  // Вуаль над сценой, пока вещи с карточки образа готовятся к примерке (05.10): сырые кадры
  // магазина под ней видны, но приглушены — понятно, что это ещё не итог.
  prepVeil: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.xl,
    backgroundColor: 'rgba(253,247,249,0.86)',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  prepTitle: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  prepSub: { fontFamily: font.regular, fontSize: 13, color: color.muted },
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
  stageSwitch: { paddingBottom: space.sm },
  // Кадр примерки той же ПРОПОРЦИИ, что в ленте «Сегодня», но не во всю ширину: на всю колонку он
  // выдавливал за экран и название образа, и рулетки, из-за чего страница читалась как одна
  // фотография. 70 % ширины (owner: «на 30 процентов меньше») оставляют кадр главным объектом и
  // возвращают на экран то, что под ним.
  mannequinToggle: {
    position: 'absolute',
    right: 10,
    top: 10,
    width: 34,
    height: 34,
    borderRadius: radius.pill,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: color.bg,
  },
  mannequinTogglePressed: { backgroundColor: color.surfaceSunk },
  tryonZoom: { width: '70%', alignSelf: 'center' },
  tryonFrame: {
    width: '100%',
    aspectRatio: 768 / 1376,
    borderRadius: radius.block,
    backgroundColor: color.surface,
  },
  tryonPartial: {
    fontFamily: font.regular,
    fontSize: 13,
    color: color.muted,
    paddingTop: space.sm,
    textAlign: 'center',
  },
  // Пояснение к развилке подбора — тем же тихим весом, что подпись-причина под приглушённой
  // рулеткой: это сноска к экрану, а не сообщение, которое надо прочесть прежде всего.
  dailyNote: {
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
    paddingHorizontal: space.gutter,
    marginTop: -6,
  },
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
