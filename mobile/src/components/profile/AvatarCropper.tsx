import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import { useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  Pressable,
  StyleSheet,
  Text,
  useWindowDimensions,
  View,
} from 'react-native';
import { Gesture, GestureDetector, GestureHandlerRootView } from 'react-native-gesture-handler';
import Animated, { useAnimatedStyle, useSharedValue } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font } from '../../theme';

interface Props {
  uri: string;
  imageW: number;
  imageH: number;
  onCancel: () => void;
  onDone: (croppedUri: string) => void;
}

const MAX_SCALE = 4;
const RING = 1200; // huge border → dims the whole screen, leaving a transparent D-circle (no-dep mask)
const OUT = 512; // output avatar size

function clamp(v: number, lo: number, hi: number): number {
  'worklet';
  return Math.min(Math.max(v, lo), hi);
}

/** Circular avatar cropper (B-04) — Instagram/Telegram-style: a round window over the photo with a
 * dimmed surround; pan + pinch to frame; the crop output is a square (filling the round avatar).
 * Stays in Expo Go (Reanimated + gesture-handler + expo-image-manipulator, on-device). */
export function AvatarCropper({ uri, imageW, imageH, onCancel, onDone }: Props) {
  const { width: SW, height: SH } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const [busy, setBusy] = useState(false);

  const BAR = 110 + insets.bottom; // bottom action bar height
  const areaTop = insets.top;
  const areaBottom = SH - BAR;
  const cx = SW / 2;
  const cy = (areaTop + areaBottom) / 2;
  const D = Math.max(160, Math.min(SW - 48, areaBottom - areaTop - 24)); // crop circle diameter
  // Base scale that makes the image COVER the DxD square (smaller side → D); pinch zooms from here.
  const f = D / Math.min(imageW, imageH);
  const baseW = imageW * f;
  const baseH = imageH * f;

  const scale = useSharedValue(1);
  const savedScale = useSharedValue(1);
  const tx = useSharedValue(0);
  const ty = useSharedValue(0);
  const savedTx = useSharedValue(0);
  const savedTy = useSharedValue(0);

  const pan = Gesture.Pan()
    .onUpdate((e) => {
      const maxX = (baseW * scale.value - D) / 2;
      const maxY = (baseH * scale.value - D) / 2;
      tx.value = clamp(savedTx.value + e.translationX, -maxX, maxX);
      ty.value = clamp(savedTy.value + e.translationY, -maxY, maxY);
    })
    .onEnd(() => {
      savedTx.value = tx.value;
      savedTy.value = ty.value;
    });

  const pinch = Gesture.Pinch()
    .onUpdate((e) => {
      const s = clamp(savedScale.value * e.scale, 1, MAX_SCALE);
      scale.value = s;
      const maxX = (baseW * s - D) / 2;
      const maxY = (baseH * s - D) / 2;
      tx.value = clamp(tx.value, -maxX, maxX);
      ty.value = clamp(ty.value, -maxY, maxY);
    })
    .onEnd(() => {
      savedScale.value = scale.value;
      savedTx.value = tx.value;
      savedTy.value = ty.value;
    });

  const gesture = Gesture.Simultaneous(pan, pinch);

  const imageStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: tx.value }, { translateY: ty.value }, { scale: scale.value }],
  }));

  const handleDone = async () => {
    setBusy(true);
    try {
      const s = scale.value;
      const fx = f * s; // source-pixel → screen-pixel scale
      const side = D / fx;
      // Invert the on-screen transform: which source square sits under the crop circle now.
      let ox = imageW / 2 - (D / 2 + tx.value) / fx;
      let oy = imageH / 2 - (D / 2 + ty.value) / fx;
      ox = clamp(ox, 0, Math.max(0, imageW - side));
      oy = clamp(oy, 0, Math.max(0, imageH - side));
      const ref = await ImageManipulator.manipulate(uri)
        .crop({ originX: ox, originY: oy, width: side, height: side })
        .resize({ width: OUT, height: OUT })
        .renderAsync();
      const out = await ref.saveAsync({ compress: 0.9, format: SaveFormat.JPEG });
      onDone(out.uri);
    } catch {
      onCancel(); // crop failed → just close, the avatar is unchanged
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible animationType="fade" onRequestClose={onCancel} statusBarTranslucent>
      <GestureHandlerRootView style={styles.root}>
        <GestureDetector gesture={gesture}>
          <Animated.View style={styles.root}>
            <Animated.Image
              source={{ uri }}
              resizeMode="cover"
              style={[
                { position: 'absolute', width: baseW, height: baseH, left: cx - baseW / 2, top: cy - baseH / 2 },
                imageStyle,
              ]}
            />
          </Animated.View>
        </GestureDetector>

        {/* Dim everything except a transparent D-circle: a circle whose huge border IS the dim. */}
        <View
          pointerEvents="none"
          style={{
            position: 'absolute',
            top: cy - D / 2 - RING,
            left: cx - D / 2 - RING,
            width: D + 2 * RING,
            height: D + 2 * RING,
            borderRadius: (D + 2 * RING) / 2,
            borderWidth: RING,
            borderColor: 'rgba(0,0,0,0.62)',
          }}
        />
        {/* Crisp ring on the circle edge. */}
        <View
          pointerEvents="none"
          style={{
            position: 'absolute',
            top: cy - D / 2,
            left: cx - D / 2,
            width: D,
            height: D,
            borderRadius: D / 2,
            borderWidth: 2,
            borderColor: 'rgba(255,255,255,0.92)',
          }}
        />

        <View style={[styles.bar, { paddingBottom: insets.bottom + 16 }]}>
          <Text style={styles.hint}>Двигай и масштабируй</Text>
          <View style={styles.btns}>
            <Pressable
              onPress={onCancel}
              disabled={busy}
              hitSlop={8}
              style={styles.cancel}
              accessibilityRole="button"
            >
              <Text style={styles.cancelText}>Отмена</Text>
            </Pressable>
            <Pressable
              onPress={handleDone}
              disabled={busy}
              style={({ pressed }) => [styles.done, pressed ? styles.donePressed : null]}
              accessibilityRole="button"
            >
              {busy ? (
                <ActivityIndicator color={color.white} />
              ) : (
                <Text style={styles.doneText}>Готово</Text>
              )}
            </Pressable>
          </View>
        </View>
      </GestureHandlerRootView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.photoBackdrop },
  bar: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 20, paddingTop: 14, alignItems: 'center', gap: 14 },
  hint: { color: `${color.white}B8`, fontFamily: font.medium, fontSize: 13 }, // 72%
  btns: { flexDirection: 'row', alignItems: 'center', gap: 12, alignSelf: 'stretch' },
  cancel: { flex: 1, minHeight: 54, alignItems: 'center', justifyContent: 'center' },
  cancelText: { color: `${color.white}EB`, fontFamily: font.semibold, fontSize: 16 }, // 92%
  done: { flex: 1, minHeight: 54, borderRadius: 13, backgroundColor: color.primary, alignItems: 'center', justifyContent: 'center' },
  donePressed: { opacity: 0.85 },
  doneText: { color: color.white, fontFamily: font.semibold, fontSize: 16 },
});
