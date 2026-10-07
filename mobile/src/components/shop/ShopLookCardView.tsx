import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, View } from 'react-native';

import { color, font, radius } from '../../theme';
import type { ShopLookCard, ShopLookMember } from '../../types/shopApi';
import { Button } from '../ui/Button';
import { Img } from '../ui/Img';

export const LOOK_COPY = {
  cta: 'Примерить в гардеробе',
  own: 'твой',
  saved: 'из сохранённых',
  shop: 'из Shop',
} as const;

interface Props {
  card: ShopLookCard;
  busy?: boolean;
  onTry: () => void;
}

/**
 * Карточка образа в колоде Shop (владелец 04–05.10, холст кадры 12–13).
 *
 * Карточка колоды без ✕ и ♥ и без подсказок про свайп: свайп в любую сторону — пропустить,
 * его ловит дека (`ShopSwipeDeck.inserts`). Сверху день и погода, заголовок по составу (его
 * собирает сервер), коллаж вещей с меткой происхождения и одна кнопка — «Примерить в гардеробе»
 * (товары в шкаф, образ сохранён, дальше примерка в гардеробе).
 *
 * Коллаж: две вещи — две колонки; три — высокая вещь (низ или платье) справа, две слева;
 * четыре — сетка два на два. Цен нет: карточка про сочетание, а не про покупку.
 */
export function ShopLookCardView({ card, busy, onTry }: Props) {
  return (
    <View style={styles.card}>
      <View style={styles.top}>
        <Text style={styles.kicker}>{card.kicker}</Text>
        {card.temp != null ? (
          <Text style={styles.kicker}>{`${card.temp > 0 ? '+' : ''}${card.temp}°`}</Text>
        ) : null}
      </View>
      <Text style={styles.title}>{card.title}</Text>
      <ShopLookCollage members={card.members} />
      <Button label={LOOK_COPY.cta} onPress={onTry} loading={busy} style={styles.cta} />
    </View>
  );
}

/** Коллаж образа: тот же на карточке колоды и на экране `ShopLook`. Высоту задаёт родитель. */
export function ShopLookCollage({ members }: { members: ShopLookMember[] }) {
  if (members.length === 3) {
    const tallAt = Math.max(
      members.findIndex((m) => m.slot === 'BOTTOM' || m.slot === 'DRESS'),
      1,
    );
    const tall = members[tallAt];
    const rest = members.filter((_m, i) => i !== tallAt);
    return (
      <View style={styles.collage}>
        <View style={styles.col}>
          {rest.map((m, i) => (
            <Tile key={i} member={m} />
          ))}
        </View>
        <View style={styles.col}>{tall ? <Tile member={tall} /> : null}</View>
      </View>
    );
  }
  const cols = members.length === 2 ? [[members[0]], [members[1]]] : [
    members.filter((_m, i) => i % 2 === 0),
    members.filter((_m, i) => i % 2 === 1),
  ];
  return (
    <View style={styles.collage}>
      {cols.map((col, c) => (
        <View key={c} style={styles.col}>
          {col.map((m, i) => (m ? <Tile key={i} member={m} /> : null))}
        </View>
      ))}
    </View>
  );
}

function Tile({ member }: { member: ShopLookMember }) {
  return (
    <View style={styles.tile}>
      {member.photo_url ? (
        <Img uri={member.photo_url} style={StyleSheet.absoluteFill} accessibilityLabel={member.title} />
      ) : null}
      <View style={styles.tag}>
        {member.kind === 'saved' ? (
          <Ionicons name="heart" size={12} color={color.accentDeep} />
        ) : member.kind === 'shop' ? (
          <Ionicons name="bag-handle-outline" size={12} color={color.accentDeep} />
        ) : null}
        <Text style={styles.tagText}>{LOOK_COPY[member.kind]}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: radius.xl,
    backgroundColor: color.surface,
    paddingTop: 18,
    paddingHorizontal: 16,
    paddingBottom: 18,
  },
  top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  kicker: { fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  title: {
    marginTop: 6,
    fontFamily: font.bold,
    fontSize: 24,
    lineHeight: 28,
    letterSpacing: -0.4,
    color: color.ink,
  },
  collage: {
    flex: 1,
    marginTop: 14,
    flexDirection: 'row',
    gap: 10,
    padding: 10,
    borderRadius: radius.xl,
    borderWidth: 1,
    borderColor: color.line,
    backgroundColor: color.surface,
  },
  col: { flex: 1, gap: 10 },
  tile: {
    flex: 1,
    borderRadius: radius.md,
    overflow: 'hidden',
    backgroundColor: color.surfaceSunk,
  },
  tag: {
    position: 'absolute',
    left: 8,
    bottom: 8,
    height: 24,
    paddingHorizontal: 8,
    borderRadius: radius.pill,
    backgroundColor: 'rgba(253,247,249,0.94)',
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
  },
  tagText: { fontFamily: font.semibold, fontSize: 12, color: color.ink },
  cta: { marginTop: 14 },
});
