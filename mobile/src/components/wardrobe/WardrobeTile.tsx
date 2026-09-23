import { useEffect, useLayoutEffect, useRef } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, {
  cancelAnimation,
  Easing,
  ReduceMotion,
  runOnJS,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withRepeat,
  withTiming,
} from 'react-native-reanimated';

import { haptics } from '../../lib/haptics';
import { tileMarker } from '../../lib/wardrobeHome';
import { color, dur, easeOut, font, radius } from '../../theme';
import type { WardrobeItem } from '../../types/wardrobe';
import { Img } from '../ui/Img';
import { Skeleton } from '../ui/Skeleton';

interface Props {
  /** null = слот партии (D-93): вещь ещё создаётся на сервере. ФАКТИЧЕСКОЕ положение (ревью
   * 2026-09-04): заглушку партии экран рисует своим `WardrobeStubTile`, и сюда null не приходит —
   * ветка оставлена ради контракта типа, а не как живой путь. История: раньше слот рисовался
   * отдельным WardrobePendingVisual, и смена типа компонента на приходе вещи пересоздавала дерево
   * с перезапуском дыхания — стык стадий был виден (owner 2026-08-15). */
  item: WardrobeItem | null;
  onPress?: () => void;
  /** Батч (D-93): локальный кадр из галереи вместо перекачки оригинала с сервера (owner
   * 2026-08-14). С 2026-09-04 у созданной вещи в PENDING рисуется скелетон, а не фото, так что
   * этот кадр здесь читается только в полароидных состояниях; сама экономия перекачки живёт
   * в `WardrobeStubTile`. Проп и его обвязка в экране — кандидат на снос отдельным заходом. */
  overrideUri?: string;
}

const EASING = Easing.bezier(easeOut[0], easeOut[1], easeOut[2], easeOut[3]);
const PRESS_IN = { duration: 120, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const PRESS_OUT = { duration: dur.d1, easing: EASING, reduceMotion: ReduceMotion.System } as const;
const CEREMONY = { duration: dur.d3, easing: EASING, reduceMotion: ReduceMotion.System } as const;

/** Ателье: вырезанные вещи висят чуть под углом — фиксированный per-item наклон, чтобы сетка
 * читалась как рейл с одеждой, а не таблица превью. Deterministic from id → стабильно между
 * рендерами и после recycle. */
const TILTS = [-1.8, 1.2, -0.9, 1.6] as const;

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

/** «Дыхание» заглушки партии: сам кадр мягко пульсирует прозрачностью — никакой мебели поверх
 *  фото (owner 2026-08-15: шиммер-бар не понравился). Reduce-motion → статичные 0.7.
 *
 *  Относится ТОЛЬКО к заглушке (вещь ещё создаётся). Ожидание фона у уже созданной вещи с
 *  2026-09-04 рисуется скелетоном, а не дышащим фото: с пэкшотом оно длится 20–30 с вместо 1–2,
 *  и полароид с тёмным домашним кадром внутри на такой срок читался как зависание
 *  (owner: «как-то странно выглядит лоадер» → «замени на скелетон без подписи»). */
const BREATH_LO = 0.55;
const BREATH_HI = 0.85;
const BREATH_MS = 900;

/** Недоступная вещь (отдана, забронирована, просят, уезжает партнёру) — гашеный кадр вместо
 *  плашки поверх него (владелец 23.09: «просто затемняем фотку, как в играх с недоступным
 *  персонажем»). 0,38 — ниже дыхания ожидания (0,55), чтобы два состояния не путались: ждущая
 *  вещь пульсирует, недоступная стоит ровно и тускло. Подпись гасится вместе с кадром: плитка —
 *  один объект, и половинчатое затемнение читалось бы как ошибка отрисовки. */
const DIM_UNAVAILABLE = 0.38;
const DIM_TITLE = 0.45;

/** One garment in the wardrobe grid — TWO materials («Ателье»):
 *  - cutout (has_cutout + AUTO + DONE): БЕЗ коробки — прозрачный контейнер, силуэт `contain`
 *    прямо на бумаге экрана, лёгкий наклон + «земля» (тень-эллипс) под нижним краем;
 *  - original / PENDING / ORIGINAL-режим: «полароид» — surface-карточка с hairline-рамкой.
 * Переход PENDING→DONE — церемония dur.d3: скелетон размонтируется, силуэт проявляется (appear)
 * и оседает −8→0, земля проявляется, в финале haptics.arrive. Reduced-motion: мгновенный свап +
 * arrive. (До 2026-09-04 ожидание было полароидом, и церемония растворяла его рамку.)
 * A garment the owner GAVE away is washed with an «Отдана» band (wardrobe.md §7.4) — but stays
 * visible as a look reference. */
export function WardrobeTile({ item, onPress, overrideUri }: Props) {
  const showingCutout =
    item != null && item.has_cutout && item.display_mode === 'AUTO' && item.bg_status === 'DONE';
  const pending = item == null || item.bg_status === 'PENDING';
  // Вещь создана и ждёт только фон — скелетон вместо фото (см. BREATH_*). Заглушка партии
  // (item == null) остаётся на локальном кадре: показать свои фото сразу — решение owner'а
  // 2026-08-14, и его не отменяли.
  const cutting = item != null && item.bg_status === 'PENDING';
  const tilt = TILTS[(item?.id ?? 0) % 4] ?? TILTS[0];
  const reduceMotion = useReducedMotion();

  /**
   * НИ ОДНОГО текстового слоя поверх кадра (владелец 23.09). Плитка ~115 pt, и всё, что на неё
   * клали словами, оказывалось сором:
   *
   *  - пилюли происхождения («Избранное», «Из магазина») сняты совсем: «в карточке и так видно,
   *    откуда шмотка» — у товара в шторке стоит ссылка на его карточку с магазином и ценой, у
   *    чужой вещи из избранного своя ветка с объяснением;
   *  - диагональная плашка «Недоступна» / «Отдана» заменена ЗАТЕМНЕНИЕМ самого кадра — «как в
   *    играх делают с недоступным персонажем». Недоступность это свойство вещи, а не ярлык на
   *    ней, и материалу («Ателье»: вырез на бумаге / полароид) прямоугольная плашка всегда была
   *    чужой.
   *
   * Слово состояния («Отдана» против «Забронирована») осталось в шторке и в озвучке плитки —
   * `accessibilityLabel` ниже: затемнение глазами читается, скринридером нет.
   */
  // D-142: правило «доступна / нет» одно на плитку и на шторку — отбор в `tileMarker`, здесь
  // только отрисовка (с 23.09 отрисовка = гашение кадра).
  const marker = item != null ? tileMarker(item) : null;
  const unavailable = marker != null;

  // reveal: 0 = полароид, 1 = свободный силуэт. Крутит сразу рамку, наклон и землю.
  const reveal = useSharedValue(showingCutout ? 1 : 0);
  // settle: разовый «осадок» силуэта при церемонии (−8 → 0); в покое всегда 0.
  const settle = useSharedValue(0);
  // appear: проявление силуэта из скелетона (0 → 1) при церемонии; в покое всегда 1. Раньше
  // церемония растворяла полароид (reveal 0→1), но из скелетона полароида нет, и рамке
  // мелькать незачем — силуэт просто проступает и оседает.
  const appear = useSharedValue(1);
  const pressed = useSharedValue(0);
  const prevBg = useRef(item?.bg_status);

  // useLayoutEffect, не useEffect: значения шерд-вэлью для церемонии обязаны лечь ДО кадра.
  // С useEffect между рендером DONE и эффектом успевал отрисоваться один кадр с reveal=0 и
  // appear=1 — ненаклонённый силуэт на полной непрозрачности, потом резко в ноль и проявление;
  // на слабом Android под поллингом это 2–3 кадра «вспышки» (ревью 2026-09-04).
  useLayoutEffect(() => {
    const was = prevBg.current;
    prevBg.current = item?.bg_status;
    // Только item?.-доступы: с голым `item` в deps эффект перезапускался бы на каждом рефетче
    // поллинга (новая ссылка при тех же значениях).
    const cutoutNow =
      !!item?.has_cutout && item?.display_mode === 'AUTO' && item?.bg_status === 'DONE';
    if (was === 'PENDING' && cutoutNow) {
      // Церемония: фон убран прямо на глазах у владельца. Reduced-motion — структурная ветка:
      // без transforms, мгновенный свап материала, но arrive остаётся (это событие, не декор).
      // Рамки полароида в церемонии больше нет (ожидание — скелетон), поэтому reveal ставится
      // в 1 сразу, а движение — это проявление (appear) и осадок (settle) самого силуэта.
      reveal.value = 1;
      if (reduceMotion) {
        appear.value = 1;
        settle.value = 0;
        haptics.arrive();
      } else {
        settle.value = -8;
        settle.value = withTiming(0, CEREMONY);
        appear.value = 0;
        appear.value = withTiming(1, CEREMONY, (finished) => {
          if (finished) runOnJS(haptics.arrive)();
        });
      }
      return;
    }
    // Пересинхронизация без церемонии (recycle в списке, тумблер «Оригинал», FAILED) — без motion.
    reveal.value = cutoutNow ? 1 : 0;
    settle.value = 0;
    appear.value = 1;
  }, [item?.bg_status, item?.has_cutout, item?.display_mode, reduceMotion, reveal, settle, appear]);

  // PRESS: вещь чуть «снимается с вешалки» — scale 1.04 + подъём −3, земля поджимается.
  // Reduced-motion: только приглушение opacity, никаких transforms.
  const handlePressIn = () => {
    haptics.tick();
    pressed.value = withTiming(1, PRESS_IN);
  };
  const handlePressOut = () => {
    pressed.value = withTiming(0, PRESS_OUT);
  };

  const pressStyle = useAnimatedStyle(() => {
    if (reduceMotion) return { opacity: 1 - pressed.value * 0.15 };
    return {
      transform: [{ scale: 1 + pressed.value * 0.04 }, { translateY: pressed.value * -3 }],
    };
  });

  // Дыхание ожидания — то же, что у заглушки партии: переход стаб → плитка не меняет картинку.
  const breath = useSharedValue(1);
  useEffect(() => {
    // `cutting` — под скелетоном фото не смонтировано, и крутить дыхание было бы холостой
    // работой воркл ета на все 20–30 с ожидания (ревью 2026-09-04).
    if (!pending || cutting) {
      cancelAnimation(breath);
      breath.value = 1;
      return;
    }
    if (reduceMotion) {
      breath.value = 0.7;
      return;
    }
    breath.value = BREATH_LO;
    breath.value = withRepeat(withTiming(BREATH_HI, { duration: BREATH_MS, easing: EASING }), -1, true);
    return () => cancelAnimation(breath);
  }, [pending, cutting, reduceMotion, breath]);

  // Недоступная вещь гасится САМА — и вырез, и полароид (владелец 23.09). Раньше так мылся
  // только свободный силуэт отданной вещи, а остальным доставалась плашка поверх кадра.
  const wash = unavailable ? DIM_UNAVAILABLE : 1;
  const photoStyle = useAnimatedStyle(() => {
    const o = pending ? breath.value : wash * appear.value;
    if (reduceMotion) return { opacity: o };
    return {
      opacity: o,
      transform: [{ rotate: `${reveal.value * tilt}deg` }, { translateY: settle.value }],
    };
  });

  return (
    <AnimatedPressable
      style={[styles.tile, pressStyle]}
      onPress={onPress}
      onPressIn={handlePressIn}
      onPressOut={handlePressOut}
      disabled={item == null}
      accessibilityRole="button"
      // D-142: состояние озвучивается ВМЕСТЕ с названием — и это единственное место, где оно
      // теперь вообще есть словами: гашеный кадр глазами читается, скринридером нет.
      accessibilityLabel={[item?.title ?? 'Вещь в гардеробе', marker?.label.toLowerCase()]
        .filter((s) => s != null && s !== '')
        .join(', ')}
    >
      {/* Полароидный материал ОБРЕЗАЕТСЯ по карточке (photoAreaClip): без обрезки фото и чип
          выходили за рамку (owner 2026-08-14). Свободный силуэт НЕ обрезается намеренно —
          наклон и земля выглядывают за bounds, это материал «Ателье». */}
      <View style={[styles.photoArea, showingCutout ? null : styles.photoAreaClip]}>
        {cutting ? (
          // Ожидание фона: спокойный скелетон на месте кадра, без подписи и без самого фото,
          // с кружком по центру — чтобы читалось как «идёт работа», а не как пустая ячейка
          // (owner 2026-09-04). Скелетон — тот же примитив, что у остальных плейсхолдеров.
          <>
            <Skeleton width="100%" height="100%" rounded={radius.lg} style={styles.skeleton} />
            <View style={styles.spinner} pointerEvents="none">
              <ActivityIndicator color={color.muted} />
            </View>
          </>
        ) : (
          <>
            {/* Полароидный материал (заливка снизу + hairline-кант сверху) — только у НЕ выреза.
                Раньше он растворялся анимацией reveal; теперь церемония идёт из скелетона, reveal
                ставится в 1 сразу, и рамке анимироваться нечего — рендерим по условию, чтобы на
                первом кадре DONE не мелькала белая карточка (ревью 2026-09-04). */}
            {showingCutout ? null : <View style={styles.frameFill} pointerEvents="none" />}
            {/* «Земли» (тени-эллипса под вещью) больше нет — owner 2026-09-08: «убрать тени у всех
                шмоток». Силуэт стоит на голой бумаге. */}
            {/* Коробка (воздух 6 со всех сторон + радиус меньше рамочного) — у ВСЕГО полароидного
                материала, не только у пендинга: готовый «оригинал» вылезал из рамки точно так же
                (owner 2026-08-15). Свободный силуэт остаётся на старой геометрии. */}
            <Animated.View
              style={[styles.photoLayer, !showingCutout && styles.photoLayerBoxed, photoStyle]}
            >
              <Img
                // Локальный кадр (overrideUri) — только в полароидных состояниях; в PENDING сюда
                // не заходят, там скелетон (см. шапку пропсов).
                uri={pending && overrideUri ? overrideUri : item?.photo}
                style={StyleSheet.absoluteFill}
                contentFit={showingCutout ? 'contain' : 'cover'}
                // Вырез «стоит» на земле-эллипсе, а не плавает по центру плитки.
                contentPosition={showingCutout ? 'bottom center' : undefined}
                // Ключ БЕЗ item.id: на переходе «слот → вещь» id появляется, и смена recyclingKey
                // сбрасывала бы картинку (кадр тот же, uri не меняется — менять нечего).
                recyclingKey={`wardrobe-${pending && overrideUri ? overrideUri : item?.photo}`}
              />
            </Animated.View>
            {showingCutout ? null : <View style={styles.frameEdge} pointerEvents="none" />}
            {/* Слоёв поверх кадра тут больше нет вовсе: ни плашки состояния, ни пилюли
                происхождения (владелец 23.09). Недоступность несёт сам кадр — он погашен. */}
          </>
        )}
      </View>
      {/* Название придерживается до готовности: детект приносит его в середине пути, и его
          появление выдавало внутренние стадии (owner 2026-08-15). Призрак держит высоту ячейки.
          У недоступной вещи подпись на месте (плашка её больше не накрывает), но гаснет вместе
          с кадром. */}
      {pending || !item?.title ? (
        <Text style={[styles.title, styles.titleGhost]} numberOfLines={1}>
          {' '}
        </Text>
      ) : (
        <Text
          style={[styles.title, unavailable ? styles.titleDim : null]}
          numberOfLines={1}
        >
          {item.title}
        </Text>
      )}
    </AnimatedPressable>
  );
}

const styles = StyleSheet.create({
  // Ширину задаёт ячейка-обёртка в гриде (tileCell, там же кап нечётного последнего ряда).
  // Собственный maxWidth здесь считался бы от ПОЛОВИНЫ ряда → плитки в четверть экрана (баг).
  tile: { width: '100%', gap: 6 },
  // БЕЗ overflow:hidden — наклонённый силуэт и земля выглядывают за bounds намеренно.
  // Квадрат (не 0.8): меньше вертикального воздуха → ряды плотнее, сетка читается ровной.
  photoArea: { width: '100%', aspectRatio: 1 },
  // Полароид (пендинг/оригинал) режется по карточке: фото и чип не выходят за рамку.
  photoAreaClip: { borderRadius: radius.lg, overflow: 'hidden' },
  // «Полароид»: surface-заливка ПОД фото + hairline-кант НАД ним (иначе cover-фото съест рамку).
  frameFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.surface,
    borderRadius: radius.lg,
  },
  frameEdge: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: color.line,
  },
  photoLayer: {
    position: 'absolute',
    top: 6,
    left: 6,
    right: 6,
    bottom: 0,
    borderRadius: radius.lg,
    overflow: 'hidden',
  },
  // Полароид: фото с воздухом СО ВСЕХ сторон и радиусом заметно меньше рамки — «выползание из
  // белого контейнера» (owner) шло от совпадающего радиуса при прижатом низе: кривая фото
  // визуально перекрывала кривую рамки, и белый кант читался нулевым.
  photoLayerBoxed: { top: 8, left: 8, right: 8, bottom: 8, borderRadius: radius.sm },
  // «Земля»: сплюснутый эллипс-тень под нижним краем силуэта (тон = shadow-роза #7c3350).
  ground: {
    position: 'absolute',
    bottom: -2,
    alignSelf: 'center',
    width: '70%',
    height: 10,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(124,51,80,0.14)',
  },
  // Плашки «Отдана»/«Недоступна» и пилюли происхождения сняты 23.09 — состояние несёт гашеный
  // кадр (DIM_UNAVAILABLE), происхождение живёт в шторке вещи.
  // По центру под вещью — левое выравнивание при разноширинных силуэтах давало рваный край.
  // 12px: в 3-колоночном гриде плитка ~115pt, 13px резал подписи слишком жадно.
  // Название приглушено до `muted`: в сетке главный объект — сама вещь, а подпись под ней
  // служебная. Полным ink'ом двенадцать подписей подряд спорили с вырезками за внимание.
  title: {
    fontFamily: font.medium,
    fontSize: 12,
    color: color.muted,
    paddingHorizontal: 2,
    textAlign: 'center',
  },
  titleGhost: { opacity: 0 },
  titleDim: { opacity: DIM_TITLE },
  // Скелетон ожидания фона занимает всю область кадра — та же геометрия, что у полароида,
  // чтобы сетка не дёргалась на смене материала.
  skeleton: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 },
  spinner: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
