import { Ionicons } from '@expo/vector-icons';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useEffect, useState } from 'react';
import { AccessibilityInfo, Image, Modal, Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptics } from '../../lib/haptics';
import { noteRewardMoment } from '../../lib/momentSession';
import { useItemSent } from '../../store/itemSent';
import { color, font, radius, shadow, space } from '../../theme';

import thanksAnim from '../../assets/lottie/chosen.json';

/**
 * «Спасибо, что отдаёшь» — экран благодарности сразу после публикации вещи (owner 2026-08-21).
 *
 * Повод: после загрузки человека молча выкидывало в «Мои вещи», где новая вещь лежала внизу
 * списка и её не было видно без прокрутки. Порядок групп мы поправили отдельно, но сам момент
 * отдачи оставался бессобытийным — а это единственное, ради чего продукт существует.
 *
 * СОСЕД церемонии, а не её третий вид. `SignatureMomentHost` заведён под два пика воронки и
 * завязан на сделку; по мандату ux-гейта видами он не обрастает — ровно так же поступил
 * `EventAnnouncementHost`. Делим только техническую обвязку: RN `<Modal>` поверх табов,
 * safe-area, reduced-motion, тап-в-любом-месте плюс явный крестик.
 *
 * Две вещи выдержаны намеренно:
 * · Зелёный `giveDeep`, а не роза. Цветовой закон приложения: роза = «беру», зелёный = «отдаю»,
 *   и это как раз отдача.
 * · Хаптика `commit`, а НЕ `moment`. `moment` зарезервирован за двумя социальными пиками
 *   (lib/haptics.ts); расплескать его по третьему поводу значит обесценить оба.
 */
export function ItemSentHost() {
  const card = useItemSent((s) => s.card);
  const hide = useItemSent((s) => s.hide);
  const insets = useSafeAreaInsets();
  const [reduceMotion, setReduceMotion] = useState(false);

  useEffect(() => {
    let alive = true;
    void AccessibilityInfo.isReduceMotionEnabled().then((v) => alive && setReduceMotion(v));
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduceMotion);
    return () => {
      alive = false;
      sub.remove();
    };
  }, []);

  useEffect(() => {
    if (card == null) return;
    haptics.commit(); // «улетело» — не `moment`, он занят двумя пиками
    // D-125: см. `SignatureMomentHost` — анонс образа дня в эту сессию уже не поднимется.
    noteRewardMoment();
  }, [card?.key, card]);

  if (card == null) return null;

  return (
    <Modal transparent visible animationType="fade" statusBarTranslucent onRequestClose={hide}>
      <Pressable
        style={styles.backdrop}
        onPress={hide}
        accessibilityViewIsModal
        accessibilityLabel="Спасибо, что отдаёшь. Коснись, чтобы закрыть."
      >
        <View pointerEvents="none" style={styles.glow} />

        <Pressable
          style={[styles.close, { top: insets.top + space.sm }]}
          onPress={hide}
          hitSlop={12}
          accessibilityRole="button"
          accessibilityLabel="Закрыть"
        >
          <Ionicons name="close" size={26} color={color.onAccent} />
        </Pressable>

        <View style={styles.center} pointerEvents="box-none">
          {reduceMotion ? (
            <LottieView
              source={thanksAnim as unknown as AnimationObject}
              autoPlay={false}
              loop={false}
              progress={0.65}
              style={styles.lottie}
            />
          ) : (
            <LottieView
              source={thanksAnim as unknown as AnimationObject}
              autoPlay
              loop={false}
              style={styles.lottie}
            />
          )}

          <View style={[styles.photoCard, shadow.float]}>
            {card.photo ? (
              <Image source={{ uri: card.photo }} style={styles.photo} resizeMode="cover" />
            ) : (
              <View style={[styles.photo, styles.photoEmpty]} />
            )}
            {card.title ? (
              <Text style={styles.photoTitle} numberOfLines={1}>
                {card.title}
              </Text>
            ) : null}
          </View>

          <Text style={styles.title}>Спасибо, что отдаёшь</Text>
          {/* Две ОТДЕЛЬНЫЕ строки, а не одна с переносом по месту (owner 2026-08-21): перенос
              по ширине зависит от кегля, языка и размера экрана, а здесь он смысловой —
              сначала что будет, потом сколько ждать. */}
          <Text style={[styles.sub, styles.subFirst]}>Проверим и покажем в ленте</Text>
          <Text style={styles.sub}>Обычно это занимает пару минут</Text>

          {/* Белая «пилюля» с текстом цвета фона — тот же приём, что у SignatureMomentHost на
              его drench'е. Примитив `Button` здесь не годится ни одним вариантом: `give` — это
              зелёная заливка, и на зелёном фоне она растворялась в нём (владелец увидел кнопку
              как голый текст), `primary` графитовый почти сливается, `ghost` даёт розовую рамку
              на зелёном. */}
          <Pressable
            style={styles.cta}
            onPress={hide}
            accessibilityRole="button"
            accessibilityLabel="Ура! Закрыть"
          >
            <Text style={styles.ctaText}>Ура!</Text>
          </Pressable>
        </View>
      </Pressable>
    </Modal>
  );
}

const styles = StyleSheet.create({
  // Зелёный drench: это отдача (цветовой закон — роза «беру», зелёный «отдаю»).
  backdrop: { flex: 1, backgroundColor: color.giveDeep, alignItems: 'center', justifyContent: 'center' },
  glow: {
    position: 'absolute',
    width: 320,
    height: 320,
    borderRadius: 160,
    backgroundColor: color.give,
    opacity: 0.35,
  },
  close: { position: 'absolute', right: space.gutter },
  center: { alignItems: 'center', paddingHorizontal: space.gutter, gap: 12 },
  subFirst: { marginBottom: -6 }, // две подписи читаются как абзац, а не как два блока
  lottie: { width: 220, height: 220 },
  photoCard: {
    backgroundColor: color.bg,
    borderRadius: radius.lg,
    padding: 8,
    alignItems: 'center',
    gap: 6,
    maxWidth: 240,
  },
  photo: { width: 132, height: 132, borderRadius: radius.md },
  photoEmpty: { backgroundColor: color.surfaceSunk },
  photoTitle: { fontFamily: font.medium, fontSize: 14, color: color.ink, maxWidth: 200 },
  title: {
    fontFamily: font.display,
    fontSize: 26,
    letterSpacing: -0.6,
    color: color.onDeep,
    textAlign: 'center',
    marginTop: 4,
  },
  sub: {
    fontFamily: font.regular,
    fontSize: 15,
    lineHeight: 22,
    color: color.onDeepMuted,
    textAlign: 'center',
    maxWidth: 300,
  },
  cta: {
    backgroundColor: color.white,
    borderRadius: radius.pill,
    paddingVertical: 15,
    paddingHorizontal: 32,
    minWidth: 220,
    alignItems: 'center',
    marginTop: 8,
    ...shadow.card,
  },
  ctaText: { fontFamily: font.bold, fontSize: 16, color: color.giveDeep },
});
