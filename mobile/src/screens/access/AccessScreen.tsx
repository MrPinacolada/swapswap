/**
 * A1 «Доступ на 30 дней» — Android (SWAP 2.0, волна 6, `24-wave6-spec.md` 2.3, 3.2, бриф 3.7;
 * холст v102 `AccPay*`). На iOS Metro берёт `AccessScreen.ios.tsx` — экран бота: этот файл с ценами
 * и кассой в iOS-бандл не попадает вовсе (Apple 3.1.1, CI-гейт кассы).
 *
 * Сверху её образ на ней, ниже Basic и Pro строками-выбором (цена и «что входит» — с сервера),
 * на исчерпанной примерке ещё пакеты. Одна графитовая кнопка, под ней «Автопродления нет…» и
 * «Условия». Оплата — страница ЮKassa во внешнем браузере; вернулась — «Проверяю оплату», опрос
 * раз в 3 с до 2 минут, тариф сменился — экран закрывается сам. Не дошло за 2 минуты — «Оплата ещё
 * не дошла», кнопки оплаты нет, чтобы не заплатила дважды.
 */
import { useNavigation, useRoute, type RouteProp } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  AppState,
  Linking,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiClientError } from '../../api/client';
import { Button } from '../../components/ui/Button';
import { Img } from '../../components/ui/Img';
import { Screen } from '../../components/ui/Screen';
import { accessLine, ceilingLine, planName } from '../../lib/access';
import { formatDayMonth, pluralRu } from '../../lib/format';
import { haptics } from '../../lib/haptics';
import {
  fetchAccessCatalog,
  startPurchase,
  type AccessCatalog,
  type BillingProduct,
  type PeriodProduct,
} from '../../lib/payments';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { accessStamp, useAccess } from '../../store/access';
import { useToast } from '../../store/toast';
import { color, font, space } from '../../theme';
import type { Features } from '../../types/features';

type Nav = NativeStackNavigationProp<RootStackParamList>;

const OFERTA = 'https://swapswap.ru/oferta';
const POLL_EVERY_MS = 3000;
const POLL_FOR_MS = 120_000;
const DAY_MS = 86_400_000;

type Option =
  | { kind: 'period'; product: PeriodProduct; title: string; sub: string; lines: string[]; note?: string }
  | { kind: 'pack'; product: BillingProduct }
  | { kind: 'paid'; title: string; sub: string; line: string };

function tryonsWord(n: number): string {
  return `${n} ${pluralRu(n, 'примерка', 'примерки', 'примерок')}`;
}

/** Что предложить: таблица 2.4 по поводу и текущему тарифу, горизонт — один срок вперёд. */
function optionsOf(f: Features, cat: AccessCatalog, trigger: string): Option[] {
  const by = (plan: 'basic' | 'pro') => cat.periods.find((p) => p.plan === plan);
  const basic = by('basic');
  const pro = by('pro');
  const out: Option[] = [];
  const end = f.period_end ? new Date(f.period_end) : null;
  const aheadSub = end
    ? `с ${formatDayMonth(end.toISOString())} по ${formatDayMonth(new Date(end.getTime() + 30 * DAY_MS).toISOString())}`
    : '30 дней';
  const proNote = f.next_plan
    ? 'Оставшиеся дни Basic, и оплаченные вперёд тоже, пересчитаю в дни Pro'
    : 'Оставшиеся дни Basic пересчитаю в дни Pro';

  // Упёрлась в потолок Basic: продлевать тот же тариф незачем, остатка он не вернёт (D-189).
  const atCeiling = ['video', 'tryon_out', 'mood', 'stylist', 'wardrobe'].includes(trigger);
  const wantBasic = f.plan === 'free' || (f.plan === 'basic' && !atCeiling);
  const wantPro = f.plan !== 'pro' || trigger === 'wall' || trigger === 'profile' || trigger === 'ending';

  if (basic && wantBasic) {
    if (f.plan === 'free') {
      out.push({ kind: 'period', product: basic, title: 'Basic', sub: '30 дней', lines: basic.includes });
    } else if (f.can_buy_ahead) {
      out.push({
        kind: 'period',
        product: basic,
        title: 'Basic вперёд',
        sub: aheadSub,
        lines: ['Ещё 30 дней того же, ничего не сгорит'],
      });
    } else if (f.next_period_end) {
      out.push({
        kind: 'paid',
        title: 'Basic вперёд',
        sub: aheadSub,
        line: `Оплачено до ${formatDayMonth(f.next_period_end)}`,
      });
    }
  }
  if (pro && wantPro) {
    if (f.plan === 'free') {
      out.push({ kind: 'period', product: pro, title: 'Pro', sub: '30 дней', lines: pro.includes });
    } else if (f.plan === 'basic') {
      out.push({ kind: 'period', product: pro, title: 'Pro', sub: '30 дней, с сегодня', lines: pro.includes, note: proNote });
    } else if (f.can_buy_ahead) {
      out.push({ kind: 'period', product: pro, title: 'Pro вперёд', sub: aheadSub, lines: pro.includes });
    } else if (f.next_period_end) {
      out.push({ kind: 'paid', title: 'Pro вперёд', sub: aheadSub, line: `Оплачено до ${formatDayMonth(f.next_period_end)}` });
    }
  }
  if (trigger === 'tryon_out') {
    const keys = f.plan === 'free' ? ['tryon_1'] : ['tryon_1', 'tryon_10'];
    for (const k of keys) {
      const p = cat.packs.find((x) => x.key === k);
      if (p) out.push({ kind: 'pack', product: p });
    }
  }
  return out;
}

/** Заголовок говорит, что откроется, а не что кончилось (владелец 04.11, D-189). */
function intro(f: Features, trigger: string, until?: string | null): { head: string; title: string; text: string } {
  const end = f.period_end ? formatDayMonth(f.period_end) : '';
  if (trigger === 'tryon_out') {
    const head = 'Ещё примерки';
    if (f.plan === 'free') return { head, title: 'Примеряй дальше с Basic или Pro', text: 'Или возьми одну примерку.' };
    if (f.plan === 'basic') return { head, title: 'В Pro примерок больше', text: 'Или возьми пакет.' };
    return { head, title: 'Ещё примерки пакетом', text: `Pro идёт до ${end}.` };
  }
  if (trigger === 'mood') {
    const head = 'Твой мудборд';
    if (f.plan === 'free') return { head, title: 'Новые версии мудборда с Basic или Pro', text: 'Перерисовывай каждую неделю.' };
    if (f.plan === 'basic') {
      return { head, title: 'В Pro три пересборки в неделю', text: until ? `В Basic следующая ${formatDayMonth(until)}.` : '' };
    }
    return { head, title: ceilingLine('mood', until) ?? '', text: 'На этой неделе все три уже нарисованы.' };
  }
  if (trigger === 'stylist') {
    const head = 'Нить';
    const text = 'Твоё сообщение осталось в чате.';
    if (f.plan === 'free') return { head, title: 'Нить продолжит с Basic или Pro', text };
    if (f.plan === 'basic') return { head, title: 'В Pro до 60 ответов в день', text };
    return { head, title: ceilingLine('stylist') ?? '', text };
  }
  if (trigger === 'wardrobe') {
    return { head: 'Шкаф', title: 'Больше вещей в Шкафу с Basic или Pro', text: 'Твои вещи на месте. Сохранять из магазинов можно и дальше.' };
  }
  if (f.plan === 'free') {
    return { head: 'Доступ на 30 дней', title: 'Сейчас бесплатный доступ', text: 'Образ на тебе каждое утро есть в Basic и Pro.' };
  }
  if (f.plan === 'basic' && f.next_period_end) {
    return {
      head: 'Доступ на 30 дней',
      title: `Basic до ${end}, потом до ${formatDayMonth(f.next_period_end)}`,
      text: 'Следующий срок уже оплачен. Перейти на Pro можно.',
    };
  }
  if (f.plan === 'basic') {
    return { head: 'Доступ на 30 дней', title: `Сейчас Basic до ${end}`, text: 'Можно продлить вперёд или перейти на Pro.' };
  }
  return { head: 'Доступ на 30 дней', title: `Сейчас Pro до ${end}`, text: 'Продлишь сейчас, и новый срок начнётся после этого.' };
}

function payLabel(o: Option | undefined, f: Features): string {
  if (!o || o.kind === 'paid') return 'Оплатить';
  if (o.kind === 'pack') return `Оплатить ${o.product.price_rub} ₽`;
  const p = o.product;
  if (f.plan === 'basic' && p.plan === 'pro') return `Перейти на Pro · ${p.price_rub} ₽`;
  if (f.plan !== 'free') return `Продлить ${planName(p.plan)} · ${p.price_rub} ₽`;
  return `Оплатить ${p.price_rub} ₽`;
}

function preselect(options: Option[], f: Features, trigger: string): string | null {
  const keys = options.filter((o) => o.kind !== 'paid').map((o) => o.product.key);
  const pro = keys.find((k) => k === 'pro_30');
  if (trigger === 'tryon_out' || trigger === 'video' || f.plan === 'basic') return pro ?? keys[0] ?? null;
  return keys.find((k) => k === 'basic_30') ?? keys[0] ?? null;
}

export function AccessScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const { trigger, photo, until } = useRoute<RouteProp<RootStackParamList, 'Access'>>().params;
  const showToast = useToast((s) => s.show);
  const features = useAccess((s) => s.features);
  const [catalog, setCatalog] = useState<AccessCatalog | null | undefined>(undefined);
  const [picked, setSelected] = useState<string | null>(null);
  const [stage, setStage] = useState<'idle' | 'opening' | 'checking' | 'late'>('idle');
  const before = useRef<string>('');

  useEffect(() => {
    track('client:access_screen_view', { trigger, platform: 'android' });
    void useAccess.getState().refresh();
    fetchAccessCatalog().then(setCatalog);
  }, [trigger]);

  const options = useMemo(
    () => (features && catalog ? optionsOf(features, catalog, trigger) : []),
    [features, catalog, trigger],
  );
  // Сразу отмечено по поводу (бриф 3.7), пока она не выбрала сама.
  const selected = picked ?? (features ? preselect(options, features, trigger) : null);

  // Оплата дошла: отпечаток доступа сменился — закрываемся. Тост даёт сокет `access:granted`; если
  // он не доехал (ожидание ещё взведено), тост здесь.
  const done = useCallback(
    (f: Features) => {
      const st = useAccess.getState();
      if (st.awaitingSince != null) {
        st.clearAwait();
        const line = accessLine(f);
        showToast(line ? `${line.replace(' до ', ' включён до ')}` : 'Оплата прошла');
      }
      haptics.arrive();
      if (nav.canGoBack()) nav.goBack();
    },
    [nav, showToast],
  );

  const poll = useCallback(async () => {
    setStage('checking');
    const started = Date.now();
    while (Date.now() - started < POLL_FOR_MS) {
      const f = await useAccess.getState().refresh();
      if (f && accessStamp(f) !== before.current) {
        done(f);
        return;
      }
      await new Promise((r) => setTimeout(r, POLL_EVERY_MS));
    }
    setStage('late');
  }, [done]);

  // Вернулась из браузера — проверяем (2.5).
  useEffect(() => {
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active' && useAccess.getState().awaitingSince != null && stage !== 'checking') {
        void poll();
      }
    });
    return () => sub.remove();
  }, [poll, stage]);

  // Сокет обогнал опрос — или пришёл, пока она ещё в браузере: тогда ожидание уже снято, опроса по
  // возвращении не будет, и закрываться надо здесь (tester волны 6).
  useEffect(() => {
    if (features && before.current && accessStamp(features) !== before.current && stage !== 'opening') {
      done(features);
    }
  }, [features, stage, done]);

  const choice = options.find((o) => o.kind !== 'paid' && o.product.key === selected);

  const pay = async () => {
    if (!choice || choice.kind === 'paid' || !features) return;
    haptics.commit();
    track('client:access_cta_tap', { trigger, product_key: choice.product.key });
    setStage('opening');
    // Отпечаток — со свежих данных, а не с закэшированных: иначе их приход, пока она в браузере,
    // выглядел бы как «доступ сменился», и экран закрылся бы с ложным тостом (tester волны 6).
    const fresh = await useAccess.getState().refresh();
    before.current = accessStamp(fresh ?? features);
    try {
      useAccess.getState().awaitPayment();
      await startPurchase(choice.product.key, trigger);
      setStage('idle');
    } catch (e) {
      useAccess.getState().clearAwait();
      setStage('idle');
      if (e instanceof ApiClientError && e.code === 'access_paid_ahead') {
        void useAccess.getState().refresh();
        showToast(e.message);
      } else {
        showToast(e instanceof ApiClientError && e.message ? e.message : 'Не получилось открыть оплату. Проверь интернет.');
      }
    }
  };

  const loading = features == null || catalog === undefined;
  const head = features ? intro(features, trigger, until) : null;
  const periods = options.filter((o) => o.kind !== 'pack');
  const packs = options.filter((o): o is Extract<Option, { kind: 'pack' }> => o.kind === 'pack');
  const busy = stage === 'checking' || stage === 'opening';
  // Pro на потолке мудборда или Нити (D-189): продавать нечего, экран только объясняет.
  const nothingToSell = features?.plan === 'pro' && (trigger === 'mood' || trigger === 'stylist');
  const unavailable = !loading && !nothingToSell && (!catalog?.enabled || options.length === 0);
  const onlyPacks = choice?.kind === 'pack';

  return (
    <Screen title={head?.head ?? 'Доступ на 30 дней'} onBack={() => nav.goBack()}>
      <StatusBar style="dark" />
      {loading ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.muted} />
        </View>
      ) : (
        <ScrollView
          contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 16 }]}
          showsVerticalScrollIndicator={false}
        >
          {head ? (
            <View style={styles.intro}>
              {photo ? <Img uri={photo} style={styles.frame} contentFit="cover" contentPosition="top" /> : null}
              <View style={styles.introText}>
                <Text style={styles.introTitle}>{head.title}</Text>
                <Text style={styles.introSub}>{head.text}</Text>
              </View>
            </View>
          ) : null}

          {unavailable ? (
            <Text style={styles.empty}>Сейчас оплатить нельзя. Загляни позже.</Text>
          ) : nothingToSell ? null : (
            <View
              accessibilityRole="radiogroup"
              style={[styles.options, stage === 'checking' || stage === 'late' ? styles.dim : null]}
            >
              {periods.map((o) =>
                o.kind === 'paid' ? (
                  <View key={o.title} style={[styles.row, styles.rowOff]} accessibilityState={{ disabled: true }}>
                    <View style={styles.rowHead}>
                      <View style={styles.dotSpace} />
                      <Text style={styles.rowTitle}>{o.title}</Text>
                    </View>
                    <Text style={styles.rowSub}>{o.sub}</Text>
                    <Text style={styles.line}>{o.line}</Text>
                  </View>
                ) : o.kind === 'period' ? (
                  <Pressable
                    key={o.product.key}
                    onPress={() => setSelected(o.product.key)}
                    disabled={busy}
                    accessibilityRole="radio"
                    accessibilityState={{ selected: selected === o.product.key }}
                    style={[styles.row, selected === o.product.key ? styles.rowOn : null]}
                  >
                    <View style={styles.rowHead}>
                      <View style={[styles.dot, selected === o.product.key ? styles.dotOn : null]} />
                      <Text style={styles.rowTitle}>{o.title}</Text>
                      <Text style={styles.price}>{o.product.price_rub} ₽</Text>
                    </View>
                    <Text style={styles.rowSub}>{o.sub}</Text>
                    {o.lines.map((line) => (
                      <View key={line} style={styles.item}>
                        <Text style={styles.itemDot}>•</Text>
                        <Text style={styles.itemText}>{line}</Text>
                      </View>
                    ))}
                    {o.note ? <Text style={styles.note}>{o.note}</Text> : null}
                  </Pressable>
                ) : null,
              )}
              {packs.length ? (
                <>
                  <Text style={styles.packsLabel}>{periods.length ? 'Или пакет примерок' : 'Пакеты примерок'}</Text>
                  <View style={styles.packs}>
                    {packs.map((o, i) => (
                      <Pressable
                        key={o.product.key}
                        onPress={() => setSelected(o.product.key)}
                        disabled={busy}
                        accessibilityRole="radio"
                        accessibilityState={{ selected: selected === o.product.key }}
                        style={[styles.pack, i > 0 ? styles.packSep : null]}
                      >
                        <View style={[styles.dot, selected === o.product.key ? styles.dotOn : null]} />
                        <Text style={styles.packName}>{tryonsWord(o.product.credits)}</Text>
                        <Text style={styles.packPrice}>{o.product.price_rub} ₽</Text>
                      </Pressable>
                    ))}
                  </View>
                </>
              ) : null}
            </View>
          )}

          <View style={styles.flex} />

          {stage === 'late' ? (
            <>
              <View style={styles.lateBox} accessibilityLiveRegion="polite">
                <Text style={styles.lateTitle}>Оплата ещё не дошла</Text>
                <Text style={styles.lateText}>
                  Если деньги списались, доступ включится сам. Второй раз платить не нужно.
                </Text>
              </View>
              <Button label="Проверить ещё раз" variant="ghost" onPress={() => void poll()} style={styles.mt12} />
              <Pressable onPress={() => nav.navigate('Feedback')} style={styles.textBtn} accessibilityRole="button">
                <Text style={styles.textBtnLabel}>Написать нам</Text>
              </Pressable>
            </>
          ) : unavailable ? null : nothingToSell ? (
            <Button label={trigger === 'stylist' ? 'Вернуться в чат' : 'Понятно'} onPress={() => nav.goBack()} />
          ) : (
            <>
              <Button
                label={stage === 'checking' ? 'Проверяю оплату' : features ? payLabel(choice, features) : 'Оплатить'}
                onPress={() => void pay()}
                loading={busy}
                disabled={busy || !choice || choice.kind === 'paid'}
              />
              <Text style={styles.fine}>
                {onlyPacks ? '' : 'Автопродления нет: через 30 дней предложу продлить. '}
                Оплата на странице ЮKassa.{' '}
                <Text style={styles.link} onPress={() => void Linking.openURL(OFERTA)} accessibilityRole="link">
                  Условия
                </Text>
              </Text>
            </>
          )}
        </ScrollView>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  scroll: { flexGrow: 1, paddingHorizontal: space.gutter },
  flex: { flex: 1, minHeight: 16 },
  intro: { marginTop: 4, flexDirection: 'row', alignItems: 'center', gap: 14 },
  frame: { width: 72, height: 96, borderRadius: 14, backgroundColor: color.surfaceSunk },
  introText: { flex: 1, gap: 3 },
  introTitle: { fontFamily: font.semibold, fontSize: 16, lineHeight: 21, color: color.ink },
  introSub: { fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
  empty: { marginTop: 24, fontFamily: font.regular, fontSize: 15, lineHeight: 21, color: color.muted },
  options: { marginTop: 16, gap: 10 },
  dim: { opacity: 0.5 },
  row: {
    paddingTop: 13,
    paddingBottom: 14,
    paddingHorizontal: 16,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: color.line,
  },
  rowOn: { backgroundColor: color.surface, borderWidth: 1.5, borderColor: color.ink },
  rowOff: { opacity: 0.55 },
  rowHead: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  dot: { width: 22, height: 22, borderRadius: 11, borderWidth: 1.5, borderColor: '#b9aab1' },
  dotOn: { borderWidth: 7, borderColor: color.ink, backgroundColor: color.surface },
  dotSpace: { width: 22, height: 22 },
  rowTitle: { flex: 1, fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: color.ink },
  price: { fontFamily: font.bold, fontSize: 17, lineHeight: 22, color: color.ink },
  rowSub: { marginTop: 1, marginLeft: 34, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  line: { marginTop: 3, marginLeft: 34, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.ink },
  // Пункт «что входит»: перенос встаёт под текст, а не под точку.
  item: { flexDirection: 'row', gap: 8, marginTop: 3, marginLeft: 34 },
  itemDot: { fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
  itemText: { flex: 1, fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.ink },
  note: { marginTop: 8, marginLeft: 34, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.primaryDeep },
  packsLabel: { marginTop: 6, marginLeft: 2, fontFamily: font.semibold, fontSize: 13, lineHeight: 18, color: color.muted },
  packs: { borderRadius: 16, borderWidth: 1, borderColor: color.line, paddingHorizontal: 16 },
  pack: { minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 12 },
  packSep: { borderTopWidth: 1, borderTopColor: color.line },
  packName: { flex: 1, fontFamily: font.regular, fontSize: 15, color: color.ink },
  packPrice: { fontFamily: font.bold, fontSize: 15, color: color.ink },
  fine: {
    marginTop: 10,
    textAlign: 'center',
    fontFamily: font.regular,
    fontSize: 13,
    lineHeight: 18,
    color: color.muted,
  },
  link: { color: color.primaryDeep, textDecorationLine: 'underline' },
  lateBox: { padding: 14, borderRadius: 14, backgroundColor: color.surfaceSunk, gap: 2 },
  lateTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
  lateText: { fontFamily: font.regular, fontSize: 14, lineHeight: 19, color: color.muted },
  mt12: { marginTop: 12 },
  textBtn: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  textBtnLabel: { fontFamily: font.semibold, fontSize: 15, color: color.muted },
});
