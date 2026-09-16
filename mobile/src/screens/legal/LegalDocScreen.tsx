import type { NativeStackScreenProps } from '@react-navigation/native-stack';
import { useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { getLegalDocument } from '../../api/legal';
import { Markdown } from '../../components/legal/Markdown';
import type { RootStackParamList } from '../../navigation/types';
import { color, font, space } from '../../theme';
import type { LegalDocument } from '../../types/legal';

type Props = NativeStackScreenProps<RootStackParamList, 'LegalDoc'>;

type State =
  | { phase: 'loading' }
  | { phase: 'ready'; doc: LegalDocument }
  | { phase: 'error' };

/** Back chevron drawn from two bars (no icon-font dependency, matches ui/icons.tsx). */
function BackChevron() {
  return (
    <View style={styles.chevron}>
      <View style={styles.chevronTop} />
      <View style={styles.chevronBottom} />
    </View>
  );
}

/** Reader for a public legal doc. Fetches GET /legal/documents/{slug} and renders the
 * Markdown body. Reachable pre-login (no auth) from the consent gate links. */
export function LegalDocScreen({ route, navigation }: Props) {
  const { slug } = route.params;
  const insets = useSafeAreaInsets();
  const [state, setState] = useState<State>({ phase: 'loading' });

  useEffect(() => {
    let alive = true;
    getLegalDocument(slug)
      .then((doc) => {
        if (alive) setState({ phase: 'ready', doc });
      })
      .catch(() => {
        if (alive) setState({ phase: 'error' });
      });
    return () => {
      alive = false;
    };
  }, [slug]);

  const title = state.phase === 'ready' ? state.doc.title : 'Документ';

  return (
    <View style={[styles.root, { paddingTop: insets.top }]}>
      <View style={styles.header}>
        <Pressable
          onPress={() => navigation.goBack()}
          hitSlop={{ top: 6, bottom: 6, left: 20, right: 10 }}
          style={styles.back}
          accessibilityRole="button"
          accessibilityLabel="Назад"
        >
          <BackChevron />
        </Pressable>
        <Text style={styles.title} numberOfLines={1}>
          {title}
        </Text>
      </View>

      {state.phase === 'loading' ? (
        <View style={styles.center}>
          <ActivityIndicator color={color.primary} />
        </View>
      ) : state.phase === 'error' ? (
        <View style={styles.center}>
          <Text style={styles.errorTitle}>Не удалось загрузить</Text>
          <Text style={styles.errorBody}>Проверь связь и попробуй открыть документ ещё раз.</Text>
        </View>
      ) : (
        <ScrollView
          contentContainerStyle={[styles.body, { paddingBottom: insets.bottom + space.xl }]}
          showsVerticalScrollIndicator={false}
        >
          <Text style={styles.version}>Версия {state.doc.version}</Text>
          <Markdown body={state.doc.body} />
        </ScrollView>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: color.bg },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
    borderBottomWidth: 1,
    borderBottomColor: color.line,
  },
  // Шеврон на поле контента (gutter 20 при полях шапки 16), а не в центре коробки 44
  // (owner 2026-09-16: «хедер не в линию по контейнеру»); цель касания добирает hitSlop.
  back: { width: 28, height: 44, alignItems: 'flex-start', justifyContent: 'center', marginLeft: 4 },
  chevron: { width: 12, height: 18, justifyContent: 'center' },
  chevronTop: {
    position: 'absolute',
    width: 11,
    height: 2.5,
    borderRadius: 2,
    backgroundColor: color.ink,
    top: 6,
    transform: [{ rotate: '-45deg' }],
  },
  chevronBottom: {
    position: 'absolute',
    width: 11,
    height: 2.5,
    borderRadius: 2,
    backgroundColor: color.ink,
    bottom: 6,
    transform: [{ rotate: '45deg' }],
  },
  title: { flex: 1, fontFamily: font.semibold, fontSize: 18, color: color.ink, paddingRight: space.md },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: space.gutter, gap: 6 },
  errorTitle: { fontFamily: font.bold, fontSize: 18, color: color.ink },
  errorBody: { fontFamily: font.regular, fontSize: 14, lineHeight: 20, color: color.muted, textAlign: 'center' },
  body: { paddingHorizontal: space.gutter, paddingTop: space.md },
  version: { fontFamily: font.medium, fontSize: 13, color: color.muted, marginBottom: 4 },
});
