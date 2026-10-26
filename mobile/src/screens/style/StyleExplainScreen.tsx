/**
 * 10г «Что учитываю в образах» (волна 3, `14-wave3-spec.md` 4.4, холст `StyleExplain`,
 * `StyleExplainSaved`): что подбор знает о ней и где это поменять (ст. 10.2-2 149-ФЗ). Пустые
 * строки (нет мудборда, нет знака, нет «не хочу») не показываются. Даты рождения нет: только знак.
 *
 * «Вернуть скрытое» снимает все скрытия в магазинах (`DELETE /shop/hidden`); журнал решений
 * остаётся историей. Любая правка действует с завтрашнего утра — образ на сегодня не пересобирается.
 */
import type { BottomSheetModal } from '@gorhom/bottom-sheet';
import { Ionicons } from '@expo/vector-icons';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import type { NativeStackNavigationProp } from '@react-navigation/native-stack';
import { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { deleteBirth } from '../../api/onboarding';
import { deleteNitPrefs, getStyleExplain, unhideAllShop } from '../../api/style';
import { TasteSheet } from '../../components/style/TasteSheet';
import { haptics } from '../../lib/haptics';
import { avoidLine, fitLine } from '../../lib/styleExplain';
import { track } from '../../lib/telemetry';
import type { RootStackParamList } from '../../navigation/types';
import { confirmDialog } from '../../store/dialog';
import { useStyleTab } from '../../store/styleTab';
import { useToast } from '../../store/toast';
import { color, font } from '../../theme';
import type { StyleExplain, StyleTasteRow } from '../../types/style';

type Nav = NativeStackNavigationProp<RootStackParamList>;
type Source = 'palette' | 'mood' | 'sign' | 'avoid' | 'hidden' | 'fit' | 'city' | 'nit';
const ACCENT = '#9b3a57';

/** То, что она правит по «изменить»; сохранённое, скрытое и «Что замечаю сама» меняются и сами,
 *  тоста не заслуживают. */
const editable = ({ saved: _s, hidden: _h, taste: _t, ...rest }: StyleExplain) => JSON.stringify(rest);

export function StyleExplainScreen() {
  const insets = useSafeAreaInsets();
  const nav = useNavigation<Nav>();
  const showToast = useToast((s) => s.show);
  const [data, setData] = useState<StyleExplain | null>(null);
  const [busy, setBusy] = useState(false);
  // Ушла править с этого экрана: снимок того, что было. Вернулась, и что-то поменялось — тост
  // «Готово…» (холст `StyleExplainSaved`); ничего не поменяла — молча.
  const editedFrom = useRef<string | null>(null);
  const tasteRef = useRef<BottomSheetModal>(null);

  const load = useCallback(() => {
    getStyleExplain()
      .then((next) => {
        const before = editedFrom.current;
        editedFrom.current = null;
        if (before != null && before !== editable(next)) {
          haptics.commit();
          showToast('Готово. В образах будет с завтрашнего утра');
        }
        setData(next);
      })
      .catch(() => undefined);
  }, [showToast]);
  useFocusEffect(load);

  const change = (source: Source, go: () => void) => {
    track('client:style_source_change', { source });
    editedFrom.current = data ? editable(data) : null;
    go();
  };

  const removeSign = async () => {
    const ok = await confirmDialog({
      title: 'Убрать знак?',
      body: 'Дата и знак удалятся. Образы и примерки останутся.',
      confirmLabel: 'Убрать',
    });
    if (!ok) return;
    track('client:style_source_change', { source: 'sign' });
    try {
      await deleteBirth();
      void useStyleTab.getState().refresh();
      haptics.commit();
      showToast('Знак убран. Учту с завтрашнего утра');
      load();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  // Волна 4, 7.5: «убрать» стирает сказанное Нити из подбора; переписка остаётся.
  const removeNit = async () => {
    const ok = await confirmDialog({
      title: 'Убрать сказанное Нити?',
      body: 'В подборе больше не будет того, что ты говорила Нити о вкусе. Переписка останется.',
      confirmLabel: 'Убрать',
    });
    if (!ok) return;
    track('client:style_source_change', { source: 'nit' });
    try {
      await deleteNitPrefs();
      haptics.commit();
      showToast('Убрала. В ленте сразу, в образах с завтрашнего утра');
      load();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    }
  };

  const unhide = async () => {
    if (busy) return;
    setBusy(true);
    track('client:style_source_change', { source: 'hidden' });
    try {
      await unhideAllShop();
      haptics.commit();
      showToast('Скрытое вернулось в магазины');
      load();
    } catch {
      showToast('Не получилось. Попробуй ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + 10 }]}>
      <Pressable onPress={() => nav.goBack()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Назад" style={styles.back}>
        <Ionicons name="chevron-back" size={24} color={color.ink} />
      </Pressable>
      <ScrollView contentContainerStyle={[styles.content, { paddingBottom: insets.bottom + 24 }]}>
        <Text style={styles.title} accessibilityRole="header">
          Что учитываю в образах
        </Text>
        <Text style={styles.lead}>Вот что я знаю о тебе и как это использую. Всё можно поправить.</Text>
        {data == null ? (
          <ActivityIndicator color={color.muted} style={styles.loading} />
        ) : (
          <View style={styles.table}>
            {data.palette.length ? (
              <Row
                title="Палитра"
                action="изменить"
                onAction={() => change('palette', () => nav.navigate('MoodResult'))}
              >
                <View style={styles.dots}>
                  {data.palette.map((c) => (
                    <View key={c.hex} style={[styles.dot, { backgroundColor: c.hex }]} />
                  ))}
                </View>
                <Text style={styles.value}>
                  {data.palette
                    .slice(0, 3)
                    .map((c) => c.name.toLowerCase())
                    .join(', ')}
                </Text>
              </Row>
            ) : null}
            {data.words.length ? (
              <Row title="Мудборд" action="изменить" onAction={() => change('mood', () => nav.navigate('MoodResult'))}>
                <Text style={styles.value}>{data.words.join(' · ')}</Text>
              </Row>
            ) : null}
            {data.sign ? (
              <Row
                title="Знак"
                action="изменить"
                onAction={() => change('sign', () => nav.navigate('StarsDate', { then: 'back' }))}
                second="убрать"
                onSecond={() => void removeSign()}
              >
                <Text style={styles.value}>{data.sign}</Text>
              </Row>
            ) : null}
            {data.avoid.length ? (
              <Row title="Не предлагаю" action="изменить" onAction={() => change('avoid', () => nav.navigate('Mood', { refine: 'avoid' }))}>
                <Text style={styles.value}>{avoidLine(data.avoid)}</Text>
              </Row>
            ) : null}
            {data.nit?.length ? (
              <Row
                title="Из разговоров с Нитью"
                action="изменить"
                onAction={() => change('nit', () => nav.navigate('Stylist', { entry: 'style' }))}
                second="убрать"
                onSecond={() => void removeNit()}
              >
                <Text style={styles.value}>{data.nit.map((p) => p.label).join(' · ')}</Text>
              </Row>
            ) : null}
            {data.taste?.length ? (
              <Row title="Что замечаю сама" action="подробнее" onAction={() => tasteRef.current?.present()}>
                <Text style={styles.value} numberOfLines={1}>
                  {tasteLine(data.taste)}
                </Text>
              </Row>
            ) : null}
            <Row
              title="Сохранённое и скрытое"
              action={data.hidden > 0 ? 'Вернуть скрытое' : undefined}
              onAction={() => void unhide()}
            >
              <Text style={styles.value}>
                {data.saved} сохранила, {data.hidden} скрыла
              </Text>
            </Row>
            <Row title="Шкаф и мерки" action="изменить" onAction={() => change('fit', () => nav.navigate('Me'))}>
              <Text style={styles.value}>{fitLine(data)}</Text>
            </Row>
            {data.city ? (
              <Row title="Город и погода" action="изменить" onAction={() => change('city', () => nav.navigate('Me'))} last>
                <Text style={styles.value}>{data.city}</Text>
              </Row>
            ) : null}
          </View>
        )}
        <Text style={styles.note}>
          Дату рождения в подборе не использую, только знак. Из переписки с Нитью беру только то, что
          ты сказала о вкусе. Точное место и данные других приложений не учитываю.
        </Text>
        <Text style={styles.note}>Подбор меняет только порядок показа.</Text>
        <Text style={styles.note}>Поменяла здесь, изменится с завтрашнего утра.</Text>
        <Pressable onPress={() => nav.navigate('LegalDoc', { slug: 'recsys' })} accessibilityRole="link" style={styles.how}>
          <Text style={styles.howText}>Как это работает ›</Text>
        </Pressable>
      </ScrollView>
      <TasteSheet ref={tasteRef} rows={data?.taste ?? []} onClose={() => tasteRef.current?.dismiss()} />
    </View>
  );
}

/** Строка «Что замечаю сама» одной строкой (решение 22.10): что ей нравится, тремя словами, как на
 *  холсте 10г («нравятся юбки, чёрное, кожа»). Нет таких — первая строка; подробности в шторке. */
function tasteLine(rows: StyleTasteRow[]): string {
  const row = rows.find((r) => r.key === 'likes') ?? rows[0]!;
  const words = row.words.slice(0, 3).join(', ');
  return row.key === 'likes' ? `нравятся ${words}` : `${row.title.toLowerCase()}: ${words}`;
}

function Row({
  title,
  children,
  action,
  onAction,
  second,
  onSecond,
  last = false,
}: {
  title: string;
  children: React.ReactNode;
  action?: string;
  onAction?: () => void;
  second?: string;
  onSecond?: () => void;
  last?: boolean;
}) {
  return (
    <View style={[styles.row, !last && styles.rowLine]}>
      <View style={styles.rowBody}>
        <Text style={styles.rowTitle}>{title}</Text>
        {children}
      </View>
      {action ? (
        <Pressable onPress={onAction} hitSlop={8} accessibilityRole="button" style={styles.action}>
          <Text style={styles.actionText}>{action}</Text>
        </Pressable>
      ) : null}
      {second ? (
        <Pressable onPress={onSecond} hitSlop={8} accessibilityRole="button" style={styles.action}>
          <Text style={styles.actionText}>{second}</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  back: { marginLeft: 10, width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  content: { paddingHorizontal: 20 },
  // Холст `StyleExplain`: заголовок Unbounded 22/27, строки 56, текст строки 15/20.
  title: {
    marginTop: 6,
    fontFamily: font.display,
    fontSize: 22,
    lineHeight: 27,
    letterSpacing: -0.4,
    color: color.ink,
  },
  lead: { marginTop: 6, fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted },
  loading: { marginTop: 32 },
  table: {
    marginTop: 14,
    borderRadius: 16,
    backgroundColor: color.surface,
    borderWidth: 1,
    borderColor: '#e6d6dc',
    overflow: 'hidden',
  },
  row: { minHeight: 56, paddingHorizontal: 14, paddingVertical: 7, flexDirection: 'row', alignItems: 'center', gap: 10 },
  rowLine: { borderBottomWidth: 1, borderBottomColor: '#e6d6dc' },
  rowBody: { flex: 1 },
  rowTitle: { fontFamily: font.semibold, fontSize: 15, lineHeight: 20, color: color.ink },
  value: { fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  dots: { marginTop: 4, marginBottom: 2, flexDirection: 'row', gap: 4 },
  dot: { width: 16, height: 16, borderRadius: 8, borderWidth: 1, borderColor: '#e6d6dc' },
  action: { minHeight: 44, justifyContent: 'center' },
  actionText: { fontFamily: font.semibold, fontSize: 14, color: ACCENT },
  note: { marginTop: 8, fontFamily: font.regular, fontSize: 13, lineHeight: 18, color: color.muted },
  how: { marginTop: 10, minHeight: 44, justifyContent: 'center', alignSelf: 'flex-start' },
  howText: { fontFamily: font.semibold, fontSize: 14, color: ACCENT },
});
