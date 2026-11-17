/**
 * Шторка исчерпания (SPEC-2, шаг 6; D-192; холст v119, Д13–Д15). Сосед навигатора в `App.tsx`:
 * зовут её лента, конструктор образа и Нить через `openLimit` (`lib/paywall.ts`).
 *
 * Два выхода: первый и главный — когда будет снова, тёмная «Хорошо»; второй — контурная «Открыть
 * сейчас · от N ₽» на прежний экран доступа (на iPhone без цены, под ней «Откроется Telegram»).
 * Образ на фото у бесплатной, пока награда недели не взята, — ещё ссылка «Снять вещь ›».
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { track } from '../../lib/telemetry';
import { type LimitSheetData, useLimitSheet } from '../../store/limitSheet';
import { color, font } from '../../theme';

type Choice = 'wait' | 'open_now' | 'close';

export function LimitSheetHost() {
  const insets = useSafeAreaInsets();
  const ref = useRef<BottomSheetModal>(null);
  // Что на экране — копией: следующий показ не должен менять текст во время закрытия.
  const [data, setData] = useState<LimitSheetData | null>(null);
  const chosen = useRef(false);

  useEffect(
    () =>
      useLimitSheet.subscribe((s, prev) => {
        if (s.seq === prev.seq || !s.shown) return;
        chosen.current = false;
        setData(s.shown);
        ref.current?.present();
        track('client:limit_shown', {
          part: s.shown.part,
          trigger: 'tryon_out',
          platform: Platform.OS,
        });
      }),
    [],
  );

  const finish = useCallback(
    (choice: Choice, then?: () => void) => {
      if (!data || chosen.current) return;
      chosen.current = true;
      track('client:limit_choice', { part: data.part, choice });
      ref.current?.dismiss();
      then?.();
    },
    [data],
  );

  const ios = Platform.OS === 'ios';
  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      onDismiss={() => finish('close')}
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.6} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 16 }]}>
        {data ? (
          <>
            <Text style={styles.title} accessibilityRole="header">
              {data.title}
            </Text>
            {data.sub ? <Text style={styles.sub}>{data.sub}</Text> : null}
            {data.takeItem ? (
              <Pressable
                onPress={() => finish('close', data.onTakeItem)}
                accessibilityRole="button"
                hitSlop={8}
                style={styles.take}
              >
                <Text style={styles.takeText}>Снять вещь ›</Text>
              </Pressable>
            ) : null}
            <View style={styles.actions}>
              <Pressable
                onPress={() => finish('wait')}
                accessibilityRole="button"
                style={({ pressed }) => [styles.btn, styles.btnMain, pressed && styles.pressed]}
              >
                <Text style={[styles.btnText, styles.btnMainText]}>Хорошо</Text>
              </Pressable>
              {data.canOpen ? (
                <Pressable
                  onPress={() => finish('open_now', data.openNow)}
                  accessibilityRole="button"
                  style={({ pressed }) => [styles.btn, styles.btnLine, pressed && styles.pressed]}
                >
                  <Text style={styles.btnText}>
                    Открыть сейчас
                    {data.priceFrom != null ? <Text style={styles.price}>{` · от ${data.priceFrom} ₽`}</Text> : null}
                  </Text>
                </Pressable>
              ) : null}
              {data.canOpen && ios ? <Text style={styles.note}>Откроется Telegram</Text> : null}
            </View>
          </>
        ) : null}
      </BottomSheetView>
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  bg: {
    backgroundColor: color.surface,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
  },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 10 },
  title: {
    fontFamily: font.bold,
    fontSize: 22,
    lineHeight: 28,
    color: color.ink,
  },
  sub: {
    marginTop: 6,
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 21,
    color: color.muted,
  },
  take: {
    alignSelf: 'flex-start',
    minHeight: 44,
    marginTop: 4,
    justifyContent: 'center',
  },
  takeText: {
    fontFamily: font.semibold,
    fontSize: 15,
    color: color.accentDeep,
  },
  actions: { marginTop: 20, gap: 8 },
  btn: {
    height: 56,
    borderRadius: 13,
    alignItems: 'center',
    justifyContent: 'center',
  },
  btnMain: { backgroundColor: color.btnBg },
  btnLine: { borderWidth: 1.5, borderColor: color.line },
  btnText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  btnMainText: { color: color.white },
  price: { fontFamily: font.medium, color: color.muted },
  note: {
    marginTop: 2,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
  },
  pressed: { opacity: 0.8 },
});
