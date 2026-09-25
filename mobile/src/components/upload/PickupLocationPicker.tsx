import { Ionicons } from '@expo/vector-icons';
import * as Location from 'expo-location';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Polygon, Polyline, Yamap } from 'react-native-yamap-plus';
import type { YamapRef } from 'react-native-yamap-plus';

import { haptics } from '../../lib/haptics';
import { resolveCity } from '../../lib/cityCenters';
import { Button } from '../ui/Button';
import { color, font, radius, shadow, space, type as textStyle } from '../../theme';

export interface PickupPoint {
  lat: number;
  lon: number;
}

interface Props {
  visible: boolean;
  /** Где открыть карту. ОБЯЗАТЕЛЕН: раньше здесь стоял молчаливый фолбэк на Москву, и человек
   * в Казани получал чужой город, не понимая, почему. Решение «города нет» принимает вызывающий
   * — он единственный, кто знает контекст и может поднять выбор города вместо карты. */
  initial: PickupPoint;
  /** `initial` — это СОХРАНЁННАЯ булавка, а не центр города. Тогда живой GPS её не перебивает:
   * человек открыл карту, чтобы поправить свою точку, а не чтобы уехать на текущее место. */
  pinned?: boolean;
  onCancel: () => void;
  onConfirm: (point: PickupPoint) => void;
}

// Совпадает с радиусом отображения на бэке (geo._DISPLAY_RADIUS_M), чтобы превью читалось в масштабе.
const PREVIEW_RADIUS_M = 400;
// Отдалено настолько, чтобы ВЕСЬ 400-метровый круг помещался в видимой полосе карты и читался
// как зона — на уличном зуме он вылезал за кадр и выглядел случайной дугой.
const PICK_ZOOM = 14.5;
const _M_PER_DEG_LAT = 111_320;
/** Сколько ждём тайлы, прежде чем сказать, что карта не загрузилась. */
const MAP_TIMEOUT_MS = 8000;
/** Потолок ожидания GPS. Холодный фикс в помещении — это десятки секунд, и всё это время
 * человек уже работает с картой; ждать столько нечего. */
const GPS_TIMEOUT_MS = 6000;

/** Метров на точку экрана при данном зуме и широте — чтобы нарисовать экранный круг того же
 * размера, что и гео-круг. Формула стандартная для 256-точечных тайлов. */
function metersPerPoint(lat: number, zoom: number): number {
  return (156543.03392 * Math.cos((lat * Math.PI) / 180)) / 2 ** zoom;
}

// Круг как кольцо lat/lon-точек → рисуется НАТИВНО пунктирной Polyline (контур) + Polygon
// (заливка). Нативный `Circle` не умеет пунктир, кольцо умеет и остаётся гео-точным при зуме.
function circlePoints(c: PickupPoint, radiusM: number, n = 72): PickupPoint[] {
  const dLat = radiusM / _M_PER_DEG_LAT;
  const dLon = radiusM / (_M_PER_DEG_LAT * Math.cos((c.lat * Math.PI) / 180));
  const pts: PickupPoint[] = [];
  for (let i = 0; i <= n; i++) {
    const a = (i / n) * 2 * Math.PI;
    pts.push({ lat: c.lat + dLat * Math.cos(a), lon: c.lon + dLon * Math.sin(a) });
  }
  return pts;
}

/**
 * B-55: полноэкранный выбор места передачи (D-43, Yandex MapKit). Булавка ЗАКРЕПЛЕНА в центре —
 * человек двигает карту под ней (стандартный паттерн без мис-тапа), поэтому подтверждается ровно
 * центр камеры, читаемый императивно на «Готово».
 *
 * Зелёный круг ИЛЛЮСТРАТИВЕН ПО РАЗМЕРУ: он показывает, насколько велика зона «примерно здесь», а
 * НЕ где её увидят другие. Настоящий центр круга сдвигается от реальной точки на сервере, отдельно
 * для каждой вещи (на клиенте его не вычислить — нужен серверный секрет и id вещи).
 *
 * ЧТО ЗДЕСЬ ПОЧИНЕНО 2026-08-22 (owner-фидбэк с офлайн-теста: «точка на карте не двигается»).
 * Жалоба оказалась не одним багом, а четырьмя, и ни один из них не «жесты не доходят»:
 *
 * 1. ПРИЦЕЛ СТОЯЛ НЕ ТАМ, КУДА СМОТРЯТ. Булавка центрировалась по экрану, а нижнюю треть экрана
 *    закрывает карточка (~225dp). Человек целился примерно на 90dp ниже, чем чувствовал глазом,
 *    и нижняя половина зоны под булавкой физически не была видна. Теперь и карта, и булавка
 *    центрируются по ВИДИМОЙ полосе: карта поднята на высоту карточки, поэтому геометрический
 *    центр камеры совпадает с оптическим центром того, что человек видит.
 * 2. GPS ОТМЕНЯЛ ЖЕСТ. Асинхронный фикс координат прилетал через 5-20 секунд и телепортировал
 *    камеру обратно — буквально «двигаю, а оно не двигается / отскакивает». Плюс он безусловно
 *    затирал уже сохранённую булавку. Теперь перецентровка отменяется первым же жестом, не
 *    трогает сохранённую точку и летит плавно, чтобы читаться как «карта подъехала», а не как
 *    «мой жест отменили».
 * 3. ЕДИНСТВЕННЫЙ ДВИЖУЩИЙСЯ ОБЪЕКТ ПРЯТАЛСЯ РОВНО НА ВРЕМЯ ЖЕСТА. Круг снимался на драге, чтобы
 *    не отставать от булавки. На этом зуме тайлы малоконтрастны, и круг — единственная заметная
 *    метка; убрав её, мы гасили всю обратную связь именно тогда, когда она нужна. Теперь на время
 *    жеста показывается ЭКРАННЫЙ круг того же радиуса: отстать он не может, он прибит к экрану.
 * 4. «КАРТА НЕ ЗАГРУЗИЛАСЬ» БЫЛО НЕОТЛИЧИМО ОТ ПОЛОМКИ. Не приехали тайлы — человек видел серую
 *    заливку с булавкой и ноль объяснений. Теперь есть и ожидание, и честный отказ с выходом.
 */
export function PickupLocationPicker({ visible, initial, pinned, onCancel, onConfirm }: Props) {
  const insets = useSafeAreaInsets();
  const reduceMotion = useReducedMotion();
  const mapRef = useRef<YamapRef | null>(null);
  // Центр круга = последний УСТОЯВШИЙСЯ центр карты (обновляется на конце жеста, не покадрово).
  const [circleCenter, setCircleCenter] = useState<PickupPoint>(initial);
  const [zoom, setZoom] = useState(PICK_ZOOM);
  const [dragging, setDragging] = useState(false);
  const [dashOffset, setDashOffset] = useState(0);
  const [mapReady, setMapReady] = useState(false);
  const [mapFailed, setMapFailed] = useState(false);
  /** Высота нижней карточки — от неё считается и подъём карты, и позиция булавки. */
  const [sheetH, setSheetH] = useState(0);
  /** Человек уже трогал карту → живой GPS её больше не двигает. */
  const userMoved = useRef(false);
  /** Текущий центр камеры из событий самой карты (каждый кадр жеста и перелёта). «Готово» читает
   * его синхронно: прежний `getCameraPosition` ходил в нативку и ждал ответного события, а оно
   * временами терялось — тап ничего не делал, и «Готово» приходилось жать по многу раз
   * (owner 2026-09-24). */
  const liveCenter = useRef<PickupPoint>(initial);
  /** «Готово»/«Закрыть» срабатывают один раз на открытие: повторный тап во время закрытия не
   * должен второй раз звать родителя. */
  const closing = useRef(false);
  const drawTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const failTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const circlePts = useMemo(() => circlePoints(circleCenter, PREVIEW_RADIUS_M), [circleCenter]);
  const screenRadius = useMemo(
    () => PREVIEW_RADIUS_M / metersPerPoint(circleCenter.lat, zoom),
    [circleCenter.lat, zoom],
  );

  // На устаканивании: обвести пунктир (dashOffset N→0). Играет ОДИН раз, на открытии: 420мс
  // графики после каждого микро-довода — это церемония там, где нужен отклик.
  const drawIn = useCallback(() => {
    if (drawTimer.current) clearInterval(drawTimer.current);
    if (reduceMotion) {
      setDashOffset(0);
      return;
    }
    const start = Date.now();
    const from = 64;
    const dur = 420;
    drawTimer.current = setInterval(() => {
      const t = Math.min(1, (Date.now() - start) / dur);
      setDashOffset(from * Math.pow(1 - t, 3)); // ease-out к нулю
      if (t >= 1 && drawTimer.current) {
        clearInterval(drawTimer.current);
        drawTimer.current = null;
        setDashOffset(0);
      }
    }, 16);
  }, [reduceMotion]);

  useEffect(() => () => void (drawTimer.current && clearInterval(drawTimer.current)), []);

  // Читается один раз; идентичность стабильна по КООРДИНАТАМ, а не по ссылке — родитель отдаёт
  // новый литерал на каждый рендер, и мемо по ссылке переинициализировал нативную карту зря.
  const initialRegion = useMemo(
    () => ({ lat: initial.lat, lon: initial.lon, zoom: PICK_ZOOM }),
    [initial.lat, initial.lon],
  );

  /** Сброс на каждое открытие — иначе второй заход наследует «карта не загрузилась» и флаг
   * «уже двигали» от первого. Живёт в `onShow`, а не в эффекте: сброс — реакция на СОБЫТИЕ
   * показа, и синхронный setState в эффекте линтер (справедливо) запрещает. */
  const handleShow = useCallback(() => {
    userMoved.current = false;
    closing.current = false;
    liveCenter.current = initial;
    setMapReady(false);
    setMapFailed(false);
    setCircleCenter(initial);
    setZoom(PICK_ZOOM);
    if (failTimer.current) clearTimeout(failTimer.current);
    failTimer.current = setTimeout(() => setMapFailed(true), MAP_TIMEOUT_MS);
    // `initialRegion` читается нативной картой ОДИН раз, при инициализации, а компонент между
    // открытиями не размонтируется. Без явной команды второй заход показал бы камеру там, где
    // её оставили в прошлый раз, — то есть «открыть карту, чтобы поправить свою точку» приводило
    // бы куда угодно, только не к точке. Мгновенно (duration 0): это открытие, а не перелёт.
    mapRef.current?.setCenter(initial, PICK_ZOOM, 0, 0, 0);
    drawIn();
  }, [initial, drawIn]);

  useEffect(
    () => () => {
      if (failTimer.current) clearTimeout(failTimer.current);
    },
    [],
  );

  // Если GPS устройства внутри поддерживаемого города — открыться там (это точнее всего). При
  // отказе в разрешении, при точке далеко от всех городов запуска (дефолтный Купертино симулятора)
  // или если человек УЖЕ двигал карту — оставляем то, что было.
  useEffect(() => {
    if (!visible || pinned) return;
    let alive = true;
    (async () => {
      try {
        const { status } = await Location.requestForegroundPermissionsAsync();
        if (status !== 'granted' || !alive) return;
        // Balanced, а не High: точку всё равно обфусцирует сервер до 400 метров, а High — это
        // холодный фикс на десятки секунд. И потолок ожидания, чтобы не прилететь «потом».
        const pos = await Promise.race([
          Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }),
          new Promise<null>((r) => setTimeout(() => r(null), GPS_TIMEOUT_MS)),
        ]);
        if (!alive || pos == null) return;
        const point = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        if (resolveCity(point.lat, point.lon) == null) return; // не рядом с городом запуска
        if (userMoved.current) return; // человек уже целится сам — не отменять его жест
        setCircleCenter(point);
        liveCenter.current = point;
        // duration в СЕКУНДАХ (YMKAnimation). Плавно — движение читается как «карта подъехала».
        mapRef.current?.setCenter(point, PICK_ZOOM, 0, 0, reduceMotion ? 0 : 0.35);
      } catch {
        // no-op: остаёмся на initial
      }
    })();
    return () => {
      alive = false;
    };
  }, [visible, pinned, reduceMotion]);

  const confirm = useCallback(() => {
    if (closing.current) return;
    closing.current = true;
    // Центр — из событий камеры, без похода в нативку: закрываемся на ПЕРВЫЙ тап.
    onConfirm({ lat: liveCenter.current.lat, lon: liveCenter.current.lon });
  }, [onConfirm]);

  const cancel = useCallback(() => {
    if (closing.current) return;
    closing.current = true;
    onCancel();
  }, [onCancel]);

  /** Карта присылает события камеры — значит, она жива, даже если «загрузилась» не пришло. */
  const markAlive = useCallback(() => {
    if (failTimer.current) clearTimeout(failTimer.current);
    setMapReady(true);
    setMapFailed(false);
  }, []);

  const onSettle = useCallback(
    (e: { nativeEvent: { point: PickupPoint; zoom: number } }) => {
      const point = { lat: e.nativeEvent.point.lat, lon: e.nativeEvent.point.lon };
      liveCenter.current = point;
      setCircleCenter(point);
      setZoom(e.nativeEvent.zoom);
      setDragging(false);
      markAlive();
      haptics.tick(); // детент: жест принят и точка встала
    },
    [markAlive],
  );

  return (
    <Modal
      visible={visible}
      // fade, а не slide: нативная карта при закрытии исчезает сразу, а RN-слои (крестик, булавка,
      // карточка) уезжали вниз уже поверх экрана отдачи вещи — это и было видно (owner 2026-09-24).
      animationType="fade"
      presentationStyle="fullScreen"
      onRequestClose={cancel}
      onShow={handleShow}
    >
      <View style={styles.root}>
        {/* Карта поднята на высоту карточки: её геометрический центр (и, значит, точка, которую
            подтвердит «Готово») совпадает с центром ВИДИМОЙ полосы, а не всего экрана.
            Рендерим только после замера карточки — иначе на первом кадре карта прыгнула бы. */}
        {sheetH > 0 ? (
          <Yamap
            style={[styles.map, { top: -sheetH }]}
            initialRegion={initialRegion}
            rotateGesturesDisabled
            tiltGesturesDisabled
            onMapLoaded={() => {
              if (failTimer.current) clearTimeout(failTimer.current);
              setMapReady(true);
            }}
            onCameraPositionChange={(e) => {
              // Жест человека против программного движения: только первый снимает автонаводку.
              if (e.nativeEvent.reason === 'GESTURES') userMoved.current = true;
              liveCenter.current = { lat: e.nativeEvent.point.lat, lon: e.nativeEvent.point.lon };
              setDragging(true);
            }}
            onCameraPositionChangeEnd={onSettle}
            onMapPress={(e) => {
              // Тап по месту ВЕЗЁТ КАМЕРУ, а не ставит точку: источник правды остаётся один —
              // центр экрана. Промахнулась — тапни ещё раз, цена нулевая. Раньше тап (первое,
              // что пробует не-технический человек) не делал ровно ничего.
              userMoved.current = true;
              const p = { lat: e.nativeEvent.lat, lon: e.nativeEvent.lon };
              mapRef.current?.setCenter(p, zoom, 0, 0, reduceMotion ? 0 : 0.25);
              haptics.tick();
            }}
          >
            {!dragging ? (
              <>
                {/* заливка */}
                <Polygon
                  points={circlePts}
                  fillColor="rgba(168,66,95,0.12)"
                  strokeColor="rgba(0,0,0,0)"
                  strokeWidth={0}
                />
                {/* пунктирный контур, обводится на устаканивании через dashOffset */}
                <Polyline
                  points={circlePts}
                  strokeColor={color.accentDeep}
                  strokeWidth={2.5}
                  dashLength={7}
                  gapLength={6}
                  dashOffset={dashOffset}
                />
              </>
            ) : null}
          </Yamap>
        ) : null}

        {/* Экранный круг на время жеста — замена гео-кругу, который на драге отставал бы от
            булавки. Прибит к экрану вместе с ней, поэтому отстать не может: карта явно едет ПОД
            неподвижной парой «булавка + зона». Это и есть объяснение жестом вместо текста. */}
        {dragging && mapReady ? (
          <View style={[styles.pinArea, { bottom: sheetH }]} pointerEvents="none">
            <View
              style={[
                styles.ghostRing,
                { width: screenRadius * 2, height: screenRadius * 2, borderRadius: screenRadius },
              ]}
            />
          </View>
        ) : null}

        {/* Булавка. Центрируется по видимой полосе — вместе с камерой. pointerEvents none, чтобы
            жесты доходили до карты. Остриё капли стоит на геометрическом центре. */}
        <View
          style={[styles.pinArea, { bottom: sheetH }]}
          pointerEvents="none"
          accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
        >
          <Ionicons name="location-sharp" size={40} color={color.accentDeep} style={styles.pin} />
          <View style={styles.pinDot} />
        </View>

        {/* Ожидание тайлов. Без него серая заливка неотличима от сломанного экрана. */}
        {!mapReady && !mapFailed ? (
          <View style={[styles.pinArea, { bottom: sheetH }]} pointerEvents="none">
            <ActivityIndicator color={color.primary} />
          </View>
        ) : null}

        <View style={[styles.topBar, { top: insets.top + space.sm }]} pointerEvents="box-none">
          <Pressable
            onPress={cancel}
            style={styles.iconBtn}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Закрыть карту"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
        </View>

        <View
          style={[styles.sheet, { paddingBottom: Math.max(insets.bottom, space.md) + space.sm }]}
          onLayout={(e) => setSheetH(e.nativeEvent.layout.height)}
        >
          {mapFailed && !mapReady ? (
            <>
              <Text style={styles.sheetTitle}>Карта не загрузилась</Text>
              <Text style={styles.sheetBody}>Проверь связь и попробуй ещё раз.</Text>
              <Button
                label="Повторить"
                onPress={() => {
                  setMapFailed(false);
                  setMapReady(false);
                  setSheetH(0); // ремоунт карты: sheetH снова замерится следующим layout'ом
                  if (failTimer.current) clearTimeout(failTimer.current);
                  failTimer.current = setTimeout(() => setMapFailed(true), MAP_TIMEOUT_MS);
                }}
                style={styles.confirmBtn}
              />
            </>
          ) : (
            <>
              <Text style={styles.sheetTitle}>Где удобно передать вещь?</Text>
              {/* Инструкция ПЕРВОЙ строкой и про жест: раньше она пряталась в начале второго
                  абзаца, слитого с приватностью, и человек её просто не читал. */}
              <Text style={styles.sheetHint}>Двигай карту, булавка стоит на месте.</Text>
              <Text style={styles.sheetBody}>
                Другие увидят примерную зону такого размера, а не точный адрес.
              </Text>
              <Button
                label="Готово"
                onPress={confirm}
                disabled={!mapReady}
                style={styles.confirmBtn}
              />
            </>
          )}
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.surfaceSunk },
  map: { position: 'absolute', left: 0, right: 0, bottom: 0 },
  /** Область, по центру которой стоят булавка и экранный круг = видимая полоса карты. */
  pinArea: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Приподнимаем каплю, чтобы её остриё легло на геометрический центр (иконка ~40 высотой).
  pin: { transform: [{ translateY: -20 }] },
  pinDot: {
    position: 'absolute',
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.accentDeep,
  },
  ghostRing: {
    position: 'absolute',
    borderWidth: 2,
    borderColor: color.accentDeep,
    borderStyle: 'dashed',
    backgroundColor: 'rgba(168,66,95,0.10)',
  },
  topBar: {
    position: 'absolute',
    left: space.gutter,
    right: space.gutter,
    flexDirection: 'row',
    alignItems: 'center',
  },
  iconBtn: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    ...shadow.card,
  },
  sheet: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: color.surface,
    borderTopLeftRadius: radius.block,
    borderTopRightRadius: radius.block,
    paddingHorizontal: space.gutter,
    paddingTop: space.lg,
    gap: 6,
    ...shadow.float,
  },
  sheetTitle: { ...textStyle.h3 },
  sheetHint: { fontFamily: font.medium, fontSize: 14, lineHeight: 20, color: color.ink },
  sheetBody: { ...textStyle.micro, lineHeight: 18 },
  confirmBtn: { marginTop: 10 },
});
