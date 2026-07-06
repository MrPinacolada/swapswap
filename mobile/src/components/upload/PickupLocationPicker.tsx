import { Ionicons } from '@expo/vector-icons';
import * as Location from 'expo-location';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useReducedMotion } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Polygon, Polyline, Yamap } from 'react-native-yamap-plus';
import type { YamapRef } from 'react-native-yamap-plus';

import { resolveCity } from '../../lib/cityCenters';
import { Button } from '../ui/Button';
import { color, font, radius, shadow, space } from '../../theme';

export interface PickupPoint {
  lat: number;
  lon: number;
}

interface Props {
  visible: boolean;
  /** Where to open the map — the user's city centre (from profile) or a saved pin. Falls back to
   * Moscow only when the user has no city at all. */
  initial?: PickupPoint | null;
  onCancel: () => void;
  onConfirm: (point: PickupPoint) => void;
}

// Matches the backend display radius (geo._DISPLAY_RADIUS_M) so the preview reads at true scale.
const PREVIEW_RADIUS_M = 400;
const MOSCOW: PickupPoint = { lat: 55.7558, lon: 37.6173 };
// Zoomed out enough that the WHOLE 400 m preview circle fits on screen (above the sheet) and reads
// as a zone — at street zoom it overflowed the viewport and looked like a random arc. Exact spot
// isn't critical: the point is obfuscated to a ~400 m circle anyway.
const PICK_ZOOM = 14.5;
const _M_PER_DEG_LAT = 111_320;

// The circle as a ring of lat/lon points → drawn NATIVELY as a dashed Polyline (outline) + Polygon
// (fill). Native `Circle` can't dash; a point-ring can, and stays geo-accurate (scales with zoom).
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
 * B-55: full-screen «Место передачи» picker (D-43, Yandex MapKit). The pin is FIXED at screen
 * centre — the user drags the map under it (the standard, no-mis-tap map-picker pattern) — so what
 * they confirm is exactly the map centre, read imperatively on «Готово».
 *
 * The green circle is ILLUSTRATIVE (size only): it shows how big the «примерно здесь» zone is, NOT
 * where others will see it. The real circle's centre is shifted off the true point per-item on the
 * server (never computable on the client — it needs the server secret + the item id). The copy says
 * so plainly, so a user never reads «circle centred on my pin» as «others see my exact spot».
 */
export function PickupLocationPicker({ visible, initial, onCancel, onConfirm }: Props) {
  const insets = useSafeAreaInsets();
  const reduceMotion = useReducedMotion();
  const mapRef = useRef<YamapRef | null>(null);
  // Circle center = last SETTLED map centre (updated on gesture end, not every frame → no churn).
  const [circleCenter, setCircleCenter] = useState<PickupPoint>(initial ?? MOSCOW);
  // The zone is HIDDEN while dragging (so it doesn't lag behind the pin) and DRAWS IN on settle.
  const [showCircle, setShowCircle] = useState(true);
  const [dashOffset, setDashOffset] = useState(0);
  const drawTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const circlePts = useMemo(() => circlePoints(circleCenter, PREVIEW_RADIUS_M), [circleCenter]);

  // On settle: sweep the dashed outline into place (dashOffset N→0, ease-out) so the ring reads as
  // «drawn around». Cheap — only one number animates; the point ring stays a stable memoized ref.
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
      setDashOffset(from * Math.pow(1 - t, 3)); // ease-out toward 0
      if (t >= 1 && drawTimer.current) {
        clearInterval(drawTimer.current);
        drawTimer.current = null;
        setDashOffset(0);
      }
    }, 16);
  }, [reduceMotion]);

  useEffect(() => () => void (drawTimer.current && clearInterval(drawTimer.current)), []);

  // Read once — identity kept stable so the native map isn't re-initialised on re-render.
  const initialRegion = useMemo(
    () => ({ ...(initial ?? MOSCOW), zoom: PICK_ZOOM }),
    [initial],
  );

  // On open, if the device's GPS is inside a supported RF city, centre there (most accurate). If
  // permission is denied OR the point is far from every launch city (e.g. a simulator's Cupertino
  // default), keep `initial` — the user's own city — so the map never flings to the wrong place.
  useEffect(() => {
    if (!visible) return;
    let alive = true;
    (async () => {
      try {
        const { status } = await Location.requestForegroundPermissionsAsync();
        if (status !== 'granted') return;
        const pos = await Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.High });
        if (!alive) return;
        const point = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        if (resolveCity(point.lat, point.lon) == null) return; // not near a launch city → keep initial
        setCircleCenter(point);
        mapRef.current?.setCenter(point, PICK_ZOOM);
      } catch {
        // no-op: keep the fallback centre
      }
    })();
    return () => {
      alive = false;
    };
  }, [visible]);

  const confirm = useCallback(() => {
    // The definitive centre lives in the native map — read it live so the pin is exact even if the
    // last gesture hasn't fired its «end» yet. Fall back to the settled centre if the ref is gone.
    const map = mapRef.current;
    if (map) {
      map.getCameraPosition((pos) =>
        onConfirm({ lat: pos.point.lat, lon: pos.point.lon }),
      );
    } else {
      onConfirm(circleCenter);
    }
  }, [circleCenter, onConfirm]);

  return (
    <Modal
      visible={visible}
      animationType="slide"
      presentationStyle="fullScreen"
      onRequestClose={onCancel}
      onShow={drawIn}
    >
      <View style={styles.root}>
        <Yamap
          style={StyleSheet.absoluteFill}
          initialRegion={initialRegion}
          rotateGesturesDisabled
          tiltGesturesDisabled
          onCameraPositionChange={() => setShowCircle(false)}
          onCameraPositionChangeEnd={(e) => {
            setCircleCenter({ lat: e.nativeEvent.point.lat, lon: e.nativeEvent.point.lon });
            setShowCircle(true);
            drawIn();
          }}
        >
          {showCircle ? (
            <>
              {/* fill */}
              <Polygon
                points={circlePts}
                fillColor="rgba(168,66,95,0.12)"
                strokeColor="rgba(0,0,0,0)"
                strokeWidth={0}
              />
              {/* dashed outline, swept in on settle via dashOffset */}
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

        {/* Fixed centre pin — the aim point. pointerEvents none so drags reach the map. The teardrop
            tip sits on the exact centre (translate up by ~its height); a small dot marks the ground. */}
        <View style={styles.pinWrap} pointerEvents="none">
          <Ionicons
            name="location-sharp"
            size={40}
            color={color.accentDeep}
            style={styles.pin}
          />
          <View style={styles.pinDot} />
        </View>

        {/* Top bar */}
        <View style={[styles.topBar, { top: insets.top + space.sm }]} pointerEvents="box-none">
          <Pressable
            onPress={onCancel}
            style={styles.iconBtn}
            hitSlop={10}
            accessibilityRole="button"
            accessibilityLabel="Закрыть карту"
          >
            <Ionicons name="close" size={22} color={color.ink} />
          </Pressable>
          <View style={styles.topTitleWrap} pointerEvents="none">
            <Text style={styles.topTitle}>Место передачи</Text>
          </View>
        </View>

        {/* Bottom card: honest privacy copy + confirm */}
        <View style={[styles.sheet, { paddingBottom: Math.max(insets.bottom, space.md) + space.sm }]}>
          <Text style={styles.sheetTitle}>Наведи центр на удобное место</Text>
          <Text style={styles.sheetBody}>
            Двигай карту — булавка всегда по центру. Другие увидят примерную зону такого размера,
            а не точный адрес: её центр мы сдвигаем, точку не показываем.
          </Text>
          <Button label="Готово" onPress={confirm} style={styles.confirmBtn} />
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.surfaceSunk },
  pinWrap: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  // Lift the teardrop so its pointed tip rests on the geometric centre (icon is ~40 tall).
  pin: { transform: [{ translateY: -20 }] },
  pinDot: {
    position: 'absolute',
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: color.accentDeep,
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
  topTitleWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
  },
  topTitle: {
    fontFamily: font.semibold,
    fontSize: 16,
    color: color.ink,
    backgroundColor: color.surface,
    borderRadius: radius.pill,
    paddingHorizontal: 16,
    paddingVertical: 8,
    overflow: 'hidden',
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
    gap: 10,
    ...shadow.float,
  },
  sheetTitle: { fontFamily: font.semibold, fontSize: 17, color: color.ink },
  sheetBody: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  confirmBtn: { marginTop: 6 },
});
