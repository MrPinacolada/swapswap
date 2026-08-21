import { Ionicons } from '@expo/vector-icons';
import { useNavigation, useRoute } from '@react-navigation/native';
import type { RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import LottieView, { type AnimationObject } from 'lottie-react-native';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Linking, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getEvent } from '../../api/events';
import { EmptyState } from '../../components/ui/EmptyState';
import { Screen } from '../../components/ui/Screen';
import { Button } from '../../components/ui/Button';
import { formatEventWhen } from '../../lib/eventTime';
import type { RootStackParamList } from '../../navigation/types';
import { useToast } from '../../store/toast';
import { color, font, radius, space, type as textStyle } from '../../theme';
import type { EventDetail } from '../../types/event';

import bikeAnim from '../../assets/lottie/event-bike.json';

type Nav = NativeStackNavigationProp<RootStackParamList, 'EventDetail'>;

/** Yandex Maps route to the venue. An https link deep-links into the Yandex Maps app when installed
 * (both platforms) and falls back to the web map — no native SDK, so it works in Expo Go too. */
function routeUrl(lat: number, lon: number): string {
  return `https://yandex.ru/maps/?rtext=~${lat}%2C${lon}&rtt=auto`;
}

/** Google Calendar «add event» template (dependency-free reminder — the only one, since there's no
 * RSVP). Dates are UTC basic format YYYYMMDDTHHMMSSZ. Native expo-calendar is a post-alpha upgrade. */
function calendarUrl(e: EventDetail): string {
  const stamp = (iso: string) => new Date(iso).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
  const params = new URLSearchParams({
    action: 'TEMPLATE',
    text: e.title,
    dates: `${stamp(e.starts_at)}/${stamp(e.ends_at)}`,
    location: e.address,
    details: e.description ?? '',
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

/** #D-49: an admin-published offline-swap venue. Public info only (precise address is intentional —
 * a curated public venue, not a user's home). Anxiety-reducers (ux-gate): start + end time, a trust
 * signal, a real route link, and add-to-calendar as the sole reminder. */
export function EventDetailScreen() {
  const nav = useNavigation<Nav>();
  const { eventId } = useRoute<RouteProp<RootStackParamList, 'EventDetail'>>().params;
  const showToast = useToast((s) => s.show);
  const insets = useSafeAreaInsets();
  const [event, setEvent] = useState<EventDetail | null>(null);
  const [notFound, setNotFound] = useState(false);

  useEffect(() => {
    let alive = true;
    getEvent(eventId)
      .then((e) => alive && setEvent(e))
      .catch(() => alive && setNotFound(true)); // 404 = cancelled / ended-and-gone / unknown
    return () => {
      alive = false;
    };
  }, [eventId]);

  const openUrl = (url: string) =>
    Linking.openURL(url).catch(() => showToast('Не получилось открыть. Попробуй ещё раз.'));

  if (notFound) {
    return (
      <Screen title="Событие" onBack={() => nav.goBack()}>
        <EmptyState
          title="Событие недоступно"
          body="Возможно, оно уже завершилось или было отменено."
        />
      </Screen>
    );
  }

  if (event == null) {
    return (
      <Screen title="Событие" onBack={() => nav.goBack()}>
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      </Screen>
    );
  }

  const ended = event.status === 'ENDED';

  return (
    <Screen title="Событие" onBack={() => nav.goBack()}>
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        showsVerticalScrollIndicator={false}
      >
        <View style={styles.hero}>
          <LottieView source={bikeAnim as unknown as AnimationObject} autoPlay loop style={styles.lottie} />
        </View>

        <Text style={styles.title}>{event.title}</Text>

        {ended ? (
          <View style={styles.endedPill}>
            <Text style={styles.endedText}>Событие завершилось</Text>
          </View>
        ) : (
          <View style={styles.trust}>
            {/* 20, как у «времени» и «места» ниже: иконки образуют один левый столбец, и размер
                держится по столбцу, а не по кеглю своей строки. На 16 щит визуально проваливался
                — поймано тестировщицей в TestFlight 19.08 («иконка отличается по размеру»). */}
            <Ionicons name="shield-checkmark-outline" size={20} color={color.give} />
            <Text style={styles.trustText}>Организатор — команда SWAP</Text>
          </View>
        )}

        <View style={styles.rows}>
          <View style={styles.row}>
            <Ionicons name="time-outline" size={20} color={color.muted} />
            <Text style={styles.rowText}>{formatEventWhen(event.starts_at, event.ends_at)}</Text>
          </View>
          <View style={styles.row}>
            <Ionicons name="location-outline" size={20} color={color.muted} />
            <View style={styles.addrCol}>
              <Text style={styles.rowText}>{event.city}</Text>
              <Text style={styles.addr}>{event.address}</Text>
            </View>
          </View>
        </View>

        {event.description ? <Text style={styles.desc}>{event.description}</Text> : null}

        {ended ? (
          <Text style={styles.endedNote}>Спасибо всем, кто пришёл. Следующий своп — скоро.</Text>
        ) : null}
      </ScrollView>

      {/* Pinned footer: the CTAs stay above the home-indicator regardless of description length
          (contentContainer paddingBottom can't lift them when the content ≈ viewport height). */}
      {ended ? null : (
        <View style={[styles.footer, { paddingBottom: insets.bottom + space.md }]}>
          <Button label="Проложить маршрут" onPress={() => openUrl(routeUrl(event.lat, event.lon))} />
          <Button label="Добавить в календарь" variant="ghost" onPress={() => openUrl(calendarUrl(event))} />
        </View>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  scroll: { flex: 1 },
  content: { padding: space.gutter, gap: space.md },
  hero: {
    borderRadius: radius.xl,
    overflow: 'hidden',
    backgroundColor: color.accentTint,
    aspectRatio: 4 / 3,
    alignItems: 'center',
    justifyContent: 'center',
  },
  lottie: { width: '100%', height: '100%' },
  title: { ...textStyle.h2, marginTop: space.xs },
  trust: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  trustText: { fontFamily: font.medium, fontSize: 14, color: color.give },
  endedPill: {
    alignSelf: 'flex-start',
    backgroundColor: color.surfaceSunk,
    borderRadius: radius.pill,
    paddingVertical: 6,
    paddingHorizontal: 12,
  },
  endedText: { fontFamily: font.semibold, fontSize: 13, color: color.muted },
  rows: { gap: space.md, marginTop: space.xs },
  row: { flexDirection: 'row', alignItems: 'flex-start', gap: 12 },
  rowText: { fontFamily: font.semibold, fontSize: 16, color: color.ink },
  addrCol: { flex: 1, gap: 2 },
  addr: { fontFamily: font.regular, fontSize: 15, color: color.muted },
  desc: { fontFamily: font.regular, fontSize: 16, lineHeight: 24, color: color.ink },
  footer: {
    paddingHorizontal: space.gutter,
    paddingTop: space.md,
    gap: 10,
    backgroundColor: color.bg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: color.line,
  },
  endedNote: { fontFamily: font.regular, fontSize: 15, color: color.muted, marginTop: space.sm },
});
