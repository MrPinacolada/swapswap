/**
 * Образ Нити крупно (волна 4, 6.2: тап по плитке): раскладка, вещи списком, ♥ и «Не очень».
 * Своя вещь — карточка вещи (11д), вещь магазина — экран товара (11п) с `outEntry='stylist'`.
 */
import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { likeStylistLook, mehStylistLook, unlikeStylistLook, unmehStylistLook } from '../../api/stylist';
import { getWardrobeItem } from '../../api/wardrobe';
import { ReasonChips } from '../../components/stylist/StylistParts';
import { Img } from '../../components/ui/Img';
import { LookStage } from '../../components/wardrobe/LookStage';
import { haptics } from '../../lib/haptics';
import { MEH_REASONS, questionOf, stageItems } from '../../lib/stylist';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { replaceStylistMessage, useStylist } from '../../store/stylist';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { StylistLook, StylistLookMember, StylistMehReason } from '../../types/stylist';
import { ItemCard2Sheet, type ItemCard2Handle } from '../wardrobe2/ItemCard2Sheet';

type Nav = NativeStackNavigationProp<RootStackParamList>;

const ROLE_TEXT: Record<StylistLookMember['role'], string> = {
  own: 'Твоя',
  saved: 'Сохранённое в магазинах',
  fill: 'Из магазина · не хватает',
  complement: 'Из магазина · к образу',
  photo: 'С твоего фото',
};

export function StylistLookScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const { width } = useWindowDimensions();
  const { answerId, n } = useRoute<RouteProp<RootStackParamList, 'StylistLook'>>().params;
  const showToast = useToast((s) => s.show);
  const messages = useStylist((s) => s.messages);
  const msg = messages.find((m) => m.id === answerId) ?? null;
  const look = msg?.looks[n] ?? null;
  const photoUrl = msg ? (questionOf(messages, msg)?.photo_url ?? null) : null;
  const itemSheet = useRef<ItemCard2Handle>(null);
  const [asking, setAsking] = useState(false);

  if (!msg || !look) {
    return (
      <View style={[styles.root, styles.center, { paddingTop: insets.top }]}>
        <Text style={styles.empty}>Этого образа уже нет.</Text>
      </View>
    );
  }

  // Сообщение берём свежим из стора: пока шёл запрос, ответ мог обновиться (WS, второй тап).
  const update = (next: StylistLook) => {
    const cur = useStylist.getState().messages.find((m) => m.id === answerId);
    if (cur) replaceStylistMessage({ ...cur, looks: cur.looks.map((l, i) => (i === n ? next : l)) });
  };

  const like = () => {
    haptics.commit();
    const was = look;
    const call = look.reaction === 'like' ? unlikeStylistLook : likeStylistLook;
    update({ ...look, reaction: look.reaction === 'like' ? null : 'like', reasons: [] });
    if (look.reaction !== 'like') track('client:stylist_look_reaction', { reaction: 'like' });
    call(answerId, n)
      .then((r) => update(r.look))
      .catch((e: unknown) => {
        update(was);
        showToast(e instanceof ApiClientError ? e.message : 'Не получилось. Попробуй ещё раз.');
      });
  };

  const meh = () => {
    haptics.tick();
    const was = look;
    if (look.reaction === 'meh') {
      setAsking(false);
      update({ ...look, reaction: null, reasons: [] });
      unmehStylistLook(answerId, n)
        .then((r) => update(r.look))
        .catch(() => update(was));
      return;
    }
    setAsking(true);
    update({ ...look, reaction: 'meh', reasons: [], look_id: null });
    track('client:stylist_look_reaction', { reaction: 'meh' });
    mehStylistLook(answerId, n, [])
      .then((r) => update(r.look))
      .catch(() => update(was));
  };

  const reason = (key: string) => {
    setAsking(false);
    track('client:stylist_look_reaction', { reaction: 'meh', reason: key });
    mehStylistLook(answerId, n, [key as StylistMehReason])
      .then((r) => update(r.look))
      .catch(() => showToast('Не получилось. Попробуй ещё раз.'));
  };

  const openMember = (m: StylistLookMember) => {
    if (m.gone) return;
    if (m.wardrobe_item_id != null) {
      getWardrobeItem(m.wardrobe_item_id)
        .then((it) => itemSheet.current?.open(it))
        .catch(() => showToast('Вещи уже нет в Шкафу.'));
      return;
    }
    if (m.product_id != null) {
      track('client:stylist_shop_open', { role: m.role === 'complement' ? 'complement' : 'fill' });
      nav.navigate('ShopProduct', { id: m.product_id, source: 'stylist', outEntry: 'stylist' });
    }
  };

  const stageW = width - 48;
  const liked = look.reaction === 'like';
  const isMeh = look.reaction === 'meh';
  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <Pressable onPress={() => nav.goBack()} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
          <Ionicons name="chevron-back" size={24} color={color.ink} />
        </Pressable>
        <Text style={styles.title}>Образ от Нити</Text>
      </View>
      <ScrollView
        showsVerticalScrollIndicator={false}
        contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 24 }]}
      >
        {look.on_me === 'ready' && look.on_me_url ? (
          // Образ примеряли «На мне» (SPEC-2, шаг 12): крупно — кадр на ней, состав ниже.
          <View style={[styles.plate, styles.plateWorn, { height: stageW * 1.33 }, isMeh && styles.dim]}>
            <Img
              uri={look.on_me_url}
              style={styles.fill}
              contentFit="cover"
              contentPosition="top"
              accessibilityLabel="Образ на тебе"
            />
          </View>
        ) : (
          <View style={[styles.plate, { height: stageW * 1.2 }, isMeh && styles.dim]}>
            <LookStage items={stageItems(look)} compact width={stageW - 32} mannequin={false} />
            {photoUrl && look.members.some((m) => m.role === 'photo') ? (
              <Img uri={photoUrl} style={styles.photo} contentFit="cover" accessibilityLabel="Вещь с твоего фото" />
            ) : null}
          </View>
        )}
        {/* Пара как на «Сегодня» и «Твоём профиле»: «Не очень» контуром, «♥ Нравится» залитой и шире
            (1 : 1,6). Выбранное — галочкой, а не заливкой: «Не очень» не перетягивает акцент. */}
        <View style={styles.actions}>
          <Pressable
            onPress={meh}
            accessibilityRole="button"
            accessibilityState={{ selected: isMeh }}
            style={({ pressed }) => [styles.react, styles.mehBtn, pressed && styles.pressed]}
          >
            <Text style={styles.mehText}>{isMeh ? 'Не очень ✓' : 'Не очень'}</Text>
          </Pressable>
          <Pressable
            onPress={like}
            accessibilityRole="button"
            accessibilityLabel={liked ? 'Нравится: образ на полке' : 'Нравится: образ в Шкаф'}
            accessibilityState={{ selected: liked }}
            style={({ pressed }) => [styles.react, styles.likeBtn, pressed && styles.pressed]}
          >
            <Ionicons name="heart" size={18} color={color.white} />
            <Text style={styles.likeText}>{liked ? 'Нравится ✓' : 'Нравится'}</Text>
          </Pressable>
        </View>
        {asking ? (
          <>
            <Text style={styles.ask}>Учту. Что не так с этим образом?</Text>
            <View style={styles.bleed}>
              <ReasonChips reasons={MEH_REASONS} onPress={reason} inset={24} />
            </View>
          </>
        ) : null}
        {liked ? <Text style={styles.note}>Образ на полке в Шкафу. Вещи из магазинов — в «Из магазинов».</Text> : null}
        <View style={styles.list}>
          {look.members.map((m, i) => {
            const tappable = !m.gone && (m.wardrobe_item_id != null || m.product_id != null);
            const img = m.role === 'photo' ? photoUrl : m.image;
            return (
              <Pressable
                key={`${m.slot}-${i}`}
                onPress={() => openMember(m)}
                disabled={!tappable}
                accessibilityRole={tappable ? 'button' : undefined}
                style={[styles.row, i > 0 && styles.rowLine]}
              >
                <View style={[styles.thumb, (m.role === 'fill' || m.role === 'complement') && styles.thumbShop]}>
                  {img ? <Img uri={img} style={styles.fill} contentFit={m.role === 'photo' ? 'cover' : 'contain'} /> : null}
                </View>
                <View style={styles.rowText}>
                  <Text style={styles.word}>{m.word.charAt(0).toUpperCase() + m.word.slice(1)}</Text>
                  <Text style={styles.role}>{m.gone ? 'Вещи уже нет' : ROLE_TEXT[m.role]}</Text>
                </View>
                {tappable ? <Ionicons name="chevron-forward" size={18} color={color.muted} /> : null}
              </Pressable>
            );
          })}
        </View>
      </ScrollView>
      <ItemCard2Sheet ref={itemSheet} onChanged={() => undefined} onDeleted={() => undefined} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  center: { alignItems: 'center', justifyContent: 'center' },
  empty: { fontFamily: font.regular, fontSize: 15, color: color.muted },
  header: { height: 56, flexDirection: 'row', alignItems: 'center', paddingLeft: 4, paddingRight: 16, gap: 4 },
  back: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  title: { fontFamily: font.semibold, fontSize: 17, lineHeight: 22, color: color.ink },
  content: { paddingHorizontal: 24, paddingTop: 8 },
  plate: {
    padding: 16,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
  },
  dim: { opacity: 0.45 },
  plateWorn: { padding: 0, overflow: 'hidden' },
  photo: {
    position: 'absolute',
    left: 16,
    bottom: 16,
    width: 72,
    height: 90,
    borderRadius: 12,
    borderWidth: 2,
    borderColor: color.surface,
  },
  actions: { marginTop: 14, flexDirection: 'row', gap: 10 },
  react: { height: 56, borderRadius: 13, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8 },
  mehBtn: { flex: 1, borderWidth: 1.5, borderColor: color.line },
  mehText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  likeBtn: { flex: 1.6, backgroundColor: color.ink },
  likeText: { fontFamily: font.semibold, fontSize: 16, color: color.white },
  pressed: { opacity: 0.85 },
  ask: { marginTop: 14, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.ink },
  // Строка причин во всю ширину экрана: листается до края, первый чип — по колонке текста.
  bleed: { marginTop: 10, marginHorizontal: -24 },
  note: { marginTop: 10, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  list: { marginTop: 18 },
  row: { minHeight: 68, flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 6 },
  rowLine: { borderTopWidth: 1, borderTopColor: color.line },
  thumb: {
    width: 48,
    height: 56,
    padding: 4,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
    overflow: 'hidden',
  },
  thumbShop: { borderStyle: 'dashed', borderColor: color.muted },
  fill: { width: '100%', height: '100%' },
  rowText: { flex: 1, gap: 2 },
  word: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  role: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
});
