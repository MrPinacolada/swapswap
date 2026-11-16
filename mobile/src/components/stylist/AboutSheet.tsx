/**
 * «Про Нить» (12м, холст v95): кто она, что видит и чего не делает, «Как работают подборки»
 * (`recsys`), «Очистить переписку». Тексты — как на холсте; правка «Чего не делаю» и «Что вижу»
 * под решения 21.10 ждёт юр-правки в конце (владелец 22.10).
 */
import {
  BottomSheetBackdrop,
  type BottomSheetBackdropProps,
  BottomSheetModal,
  BottomSheetView,
} from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { forwardRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { color, font } from '../../theme';
import { NitAvatar } from './StylistParts';

interface Props {
  onHowItWorks: () => void;
  onClear: () => void;
}

export const AboutSheet = forwardRef<BottomSheetModal, Props>(function AboutSheet({ onHowItWorks, onClear }, ref) {
  const insets = useSafeAreaInsets();
  return (
    <BottomSheetModal
      ref={ref}
      enableDynamicSizing
      backdropComponent={(p: BottomSheetBackdropProps) => (
        <BottomSheetBackdrop {...p} appearsOnIndex={0} disappearsOnIndex={-1} opacity={0.5} />
      )}
      handleIndicatorStyle={styles.handle}
      backgroundStyle={styles.bg}
    >
      <BottomSheetView style={[styles.body, { paddingBottom: insets.bottom + 12 }]} accessibilityLabel="Про стилиста">
        <View style={styles.head}>
          <NitAvatar size={64} />
          <View>
            <Text style={styles.name}>Нить</Text>
            <Text style={styles.sub}>ИИ-стилист · отвечает сразу</Text>
            <Text style={styles.sub}>Ответы формирует ИИ</Text>
          </View>
        </View>
        <Text style={styles.h}>Что вижу</Text>
        <Text style={styles.p}>
          Твой Шкаф, сохранённое в магазинах, мерки из профиля и нашу переписку: помню, о чём говорили. Фото в
          полный рост не вижу.
        </Text>
        <Text style={[styles.h, styles.h2]}>Чего не делаю</Text>
        <Text style={styles.p}>
          Не оцениваю фигуру и не советую про питание и здоровье. Вещи из магазинов показываю только как
          недостающие к твоим.
        </Text>
        {/* SPEC-0-1, 4.6 (A8): короткая справка «почему закончилось и когда снова»; чисел нет. */}
        <Text style={[styles.h, styles.h2]}>Сколько ответов в день</Text>
        <Text style={styles.p}>
          Живые ответы считаются за сутки по времени твоего города, без города по Москве, и возвращаются в
          полночь. Быстрые вопросы работают всегда. С доступом ответов больше.
        </Text>
        <View style={styles.links}>
          <Pressable onPress={onHowItWorks} accessibilityRole="link" style={styles.link}>
            <Text style={styles.linkText}>Как работают подборки</Text>
            <Ionicons name="chevron-forward" size={18} color={color.muted} />
          </Pressable>
          <Pressable onPress={onClear} accessibilityRole="button" style={[styles.link, styles.linkLine]}>
            <View style={styles.flex}>
              <Text style={[styles.linkText, styles.muted]}>Очистить переписку</Text>
              <Text style={styles.note}>Нить забудет, о чём говорили</Text>
            </View>
          </Pressable>
        </View>
      </BottomSheetView>
    </BottomSheetModal>
  );
});

const styles = StyleSheet.create({
  bg: { backgroundColor: color.surface, borderTopLeftRadius: 24, borderTopRightRadius: 24 },
  handle: { width: 36, height: 4, backgroundColor: '#d8c9cf' },
  body: { paddingHorizontal: 24, paddingTop: 6 },
  flex: { flex: 1 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  name: { fontFamily: font.bold, fontSize: 20, lineHeight: 26, color: color.ink },
  sub: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  h: { marginTop: 18, fontFamily: font.bold, fontSize: 15, lineHeight: 20, color: color.ink },
  h2: { marginTop: 14 },
  p: { marginTop: 4, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  links: { marginTop: 14 },
  link: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 10 },
  linkLine: { borderTopWidth: 1, borderTopColor: color.line },
  linkText: { flex: 1, fontFamily: font.regular, fontSize: 16, lineHeight: 21, color: color.ink },
  muted: { color: color.muted },
  note: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
});
